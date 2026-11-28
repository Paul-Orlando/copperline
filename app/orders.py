"""Limit, stop and stop-limit orders, price alerts and the visitor's notifications.

An order that isn't a market order waits as "open" until the simulated price crosses its
level. `process` checks every open order and active alert against the prices after each
tick. Orders fill at their trigger price, and Risk runs twice: when the order is placed and
again when it fills. If Risk fails at the fill, the order is marked "failed" with a plain
reason. Every query filters by user_id, except `process`, which works through every visitor's
open orders and alerts and only ever touches the row it is filling.

Statuses: open, filled, cancelled, failed (and "rejected" for orders Risk refused when placed).
"""

import logging
import sqlite3
from dataclasses import dataclass
from decimal import Decimal

from app import risk
from app.db import now_iso, transaction
from app.market import Market
from app.money import cents, dec, fmt_money, fmt_shares, shares
from app.portfolio import load_holdings
from app.tickers import TICKERS, normalize, unknown_ticker_message
from app.trading import OrderRejected, apply_fill, count_trade, place_market_order

logger = logging.getLogger("copperline.orders")

ORDER_TYPES = ("market", "limit", "stop", "stop_limit")
PENDING_TYPES = ("limit", "stop", "stop_limit")
TYPE_NAMES = {"market": "market", "limit": "limit", "stop": "stop", "stop_limit": "stop-limit"}
CONDITIONS = ("above", "below")
MAX_OPEN_ORDERS = 25
MAX_ACTIVE_ALERTS = 25
MAX_PRICE = Decimal("1000000")


# --- describing orders in plain words ----------------------------------------------------------


def describe(side: str, quantity, ticker: str, order_type: str, limit=None, stop=None) -> str:
    """E.g. "buy 2 AMZN at $180.00 or lower" or "sell 5 NVDA if the price falls to $760.00"."""
    what = f"{side} {fmt_shares(quantity)} {ticker}"
    if order_type == "limit":
        return f"{what} at {fmt_money(limit)} or {'lower' if side == 'buy' else 'higher'}"
    if order_type == "stop":
        move = "rises" if side == "buy" else "falls"
        return f"{what} if the price {move} to {fmt_money(stop)}"
    if order_type == "stop_limit":
        move = "rises" if side == "buy" else "falls"
        bound = "paying no more than" if side == "buy" else "for no less than"
        return f"{what} if the price {move} to {fmt_money(stop)}, {bound} {fmt_money(limit)}"
    return what


def order_view(row: sqlite3.Row) -> dict:
    """An order as the screens and Copper see it, with a plain description."""

    def f(x):
        """A stored number as a float (None stays None)."""
        return None if x is None else float(x)

    order_type = row["order_type"] or "market"
    return {
        "id": row["id"],
        "ticker": row["ticker"],
        "name": TICKERS[row["ticker"]].name if row["ticker"] in TICKERS else None,
        "side": row["side"],
        "type": order_type,
        "type_name": TYPE_NAMES.get(order_type, order_type),
        "quantity": f(row["quantity"]),
        "amount": f(row["amount"]),
        "limit_price": f(row["limit_price"]),
        "stop_price": f(row["stop_price"]),
        "triggered": bool(row["triggered"]),
        "status": row["status"],
        "reason": row["reason"],
        "price": f(row["price"]),
        "total": f(row["cost"]),
        "realized_pnl": f(row["realized_pnl"]),
        "time": row["created_at"],
        "updated_at": row["updated_at"] or row["created_at"],
        "description": describe(
            row["side"],
            row["quantity"] or 0,
            row["ticker"],
            order_type,
            row["limit_price"],
            row["stop_price"],
        ),
        "simulated": True,
    }


# --- checks when an order is placed -----------------------------------------------------------


@dataclass(frozen=True)
class Pending:
    """A checked pending order: its quantity, prices and the price Risk checks it at."""

    ticker: str
    side: str
    order_type: str
    quantity: Decimal
    amount: Decimal | None
    limit_price: Decimal | None
    stop_price: Decimal | None
    check_price: Decimal  # the trigger price (or the limit, for a stop-limit)
    risk_reason: str | None


def _price(raw, label: str) -> Decimal:
    """A limit, stop or alert price to the cent, checked; OrderRejected if not valid."""
    if raw is None or raw == "":
        raise OrderRejected(f"Enter a {label}.")
    value = cents(dec(raw))
    if value <= 0:
        raise OrderRejected(f"The {label} must be above zero.")
    if value > MAX_PRICE:
        raise OrderRejected(f"The {label} is too high.")
    return value


def check_pending(
    conn: sqlite3.Connection,
    market: Market,
    user_id: str,
    ticker: str,
    side: str,
    order_type: str,
    quantity=None,
    amount=None,
    limit_price=None,
    stop_price=None,
) -> Pending:
    """Validate a limit, stop or stop-limit order and run Risk at its trigger price.

    Raises OrderRejected for a request that can't be an order (a missing or wrong-side price,
    an unknown ticker, a zero quantity). Risk's verdict comes back on the result.
    """
    ticker, side = normalize(ticker), (side or "").strip().lower()
    order_type = (order_type or "").strip().lower().replace("-", "_")
    if order_type not in PENDING_TYPES:
        raise OrderRejected("Choose a market, limit, stop or stop-limit order.")
    qty_in = None if quantity is None else dec(quantity)
    amount_in = None if amount is None else dec(amount)
    reason = risk.check_request(side, ticker, qty_in, amount_in)
    if reason:
        raise OrderRejected(reason)

    now = market.price(ticker)
    limit = _price(limit_price, "limit price") if order_type != "stop" else None
    stop = _price(stop_price, "stop price") if order_type != "limit" else None
    if order_type == "limit":
        if side == "buy" and limit >= now:
            raise OrderRejected(
                f"A buy limit must be below the current price ({fmt_money(now)}). "
                "To buy now, use a market order."
            )
        if side == "sell" and limit <= now:
            raise OrderRejected(
                f"A sell limit must be above the current price ({fmt_money(now)}). "
                "To sell now, use a market order."
            )
    else:
        if side == "buy" and stop <= now:
            raise OrderRejected(f"A buy stop must be above the current price ({fmt_money(now)}).")
        if side == "sell" and stop >= now:
            raise OrderRejected(f"A sell stop must be below the current price ({fmt_money(now)}).")
    if order_type == "stop_limit":
        if side == "buy" and limit < stop:
            raise OrderRejected(
                "For a buy stop-limit, the limit price must be at or above the stop price."
            )
        if side == "sell" and limit > stop:
            raise OrderRejected(
                "For a sell stop-limit, the limit price must be at or below the stop price."
            )

    check_price = limit if limit is not None else stop
    qty = shares(qty_in) if qty_in is not None else shares(amount_in / check_price)
    if qty <= 0:
        raise OrderRejected(
            "The quantity must be above zero (the smallest order is 0.0001 shares)."
        )
    holdings = load_holdings(conn, user_id)
    verdict = risk.check_fill(side, ticker, qty, check_price, holdings, market.prices())
    return Pending(ticker, side, order_type, qty, amount_in, limit, stop, check_price, verdict)


def place_order(
    conn: sqlite3.Connection,
    market: Market,
    user_id: str,
    ticker: str,
    side: str,
    order_type: str = "market",
    quantity=None,
    amount=None,
    limit_price=None,
    stop_price=None,
    trades_per_hour: int | None = None,
) -> dict:
    """Place any order. Market orders fill now; the others wait as open orders.

    Returns {"status": "filled", "fill": Fill} or {"status": "open", "order": view}.
    Raises OrderRejected with a plain reason (status 429 at the hourly trade limit).
    """
    order_type = (order_type or "market").strip().lower().replace("-", "_")
    if order_type == "market":
        q = None if quantity is None else dec(quantity)
        a = None if amount is None else dec(amount)
        return {
            "status": "filled",
            "fill": place_market_order(
                conn, market, user_id, ticker, side, q, a, trades_per_hour=trades_per_hour
            ),
        }

    with transaction(conn):
        count_trade(conn, user_id, trades_per_hour)
        try:
            p = check_pending(
                conn,
                market,
                user_id,
                ticker,
                side,
                order_type,
                quantity,
                amount,
                limit_price,
                stop_price,
            )
        except OrderRejected as exc:
            reason = exc.reason
            p = None
        else:
            reason = p.risk_reason
            if reason is None:
                open_count = conn.execute(
                    "SELECT COUNT(*) FROM orders WHERE user_id = ? AND status = 'open'",
                    (user_id,),
                ).fetchone()[0]
                if open_count >= MAX_OPEN_ORDERS:
                    reason = f"You can have up to {MAX_OPEN_ORDERS} open orders. Cancel one first."
        order_id = _insert(
            conn, user_id, ticker, side, order_type, p, reason, limit_price, stop_price
        )

    if reason is not None:
        raise OrderRejected(reason)
    row = conn.execute(
        "SELECT * FROM orders WHERE id = ? AND user_id = ?", (order_id, user_id)
    ).fetchone()
    return {"status": "open", "order": order_view(row)}


def _insert(conn, user_id, ticker, side, order_type, p: Pending | None, reason, limit, stop) -> int:
    """Store a pending order as open, or as rejected with its reason."""

    def f(x):
        """A number as a float for SQLite (None stays None)."""
        return None if x is None else float(x)

    now = now_iso()
    if p is None:
        # Rejected before it could be checked: keep what was asked, for the order history.
        values = (normalize(ticker)[:12], (side or "")[:8], None, None, None, None)
    else:
        values = (p.ticker, p.side, f(p.quantity), f(p.amount), f(p.limit_price), f(p.stop_price))
    cur = conn.execute(
        "INSERT INTO orders (user_id, ticker, side, quantity, amount, limit_price, stop_price, "
        "order_type, status, reason, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            user_id,
            *values,
            order_type,
            "open" if reason is None else "rejected",
            reason,
            now,
            now,
        ),
    )
    return cur.lastrowid


# --- reading and cancelling --------------------------------------------------------------------


def open_orders(conn: sqlite3.Connection, user_id: str) -> list[dict]:
    """This visitor's open orders, oldest first."""
    rows = conn.execute(
        "SELECT * FROM orders WHERE user_id = ? AND status = 'open' ORDER BY id", (user_id,)
    ).fetchall()
    return [order_view(r) for r in rows]


def order_history(conn: sqlite3.Connection, user_id: str, limit: int = 100) -> list[dict]:
    """Every order that isn't open, newest first: filled, cancelled, failed and rejected."""
    rows = conn.execute(
        "SELECT * FROM orders WHERE user_id = ? AND status != 'open' ORDER BY id DESC LIMIT ?",
        (user_id, limit),
    ).fetchall()
    return [order_view(r) for r in rows]


class NotFound(Exception):
    """An order or alert that isn't this visitor's, or can't change any more."""

    def __init__(self, message: str, status_code: int = 404):
        """Keep the plain message and the HTTP status for the API."""
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def cancel_order(conn: sqlite3.Connection, user_id: str, order_id: int) -> dict:
    """Cancel one of this visitor's open orders."""
    with transaction(conn):
        row = conn.execute(
            "SELECT * FROM orders WHERE id = ? AND user_id = ?", (order_id, user_id)
        ).fetchone()
        if row is None:
            raise NotFound("That order wasn't found.")
        if row["status"] != "open":
            raise NotFound(f"That order is already {row['status']}, so it can't be cancelled.", 409)
        conn.execute(
            "UPDATE orders SET status = 'cancelled', reason = 'Cancelled by you.', updated_at = ? "
            "WHERE id = ? AND user_id = ?",
            (now_iso(), order_id, user_id),
        )
        row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    return order_view(row)


# --- alerts ------------------------------------------------------------------------------------


def alert_view(row: sqlite3.Row) -> dict:
    """An alert as the screens and Copper see it."""
    return {
        "id": row["id"],
        "ticker": row["ticker"],
        "name": TICKERS[row["ticker"]].name if row["ticker"] in TICKERS else None,
        "condition": row["condition"],
        "price": float(row["price"]),
        "status": row["status"],
        "triggered_price": None
        if row["triggered_price"] is None
        else float(row["triggered_price"]),
        "time": row["created_at"],
        "triggered_at": row["triggered_at"],
        "description": f"{row['ticker']} {row['condition']} {fmt_money(row['price'])}",
        "simulated": True,
    }


def check_alert(market: Market, ticker: str, condition: str, price) -> tuple[str, str, Decimal]:
    """Validate an alert. Returns (ticker, condition, level); raises OrderRejected if not valid."""
    symbol = normalize(ticker)
    if symbol not in TICKERS:
        raise OrderRejected(unknown_ticker_message(ticker))
    condition = (condition or "").strip().lower()
    if condition not in CONDITIONS:
        raise OrderRejected("An alert is for a price above or below a level.")
    level = _price(price, "alert price")
    now = market.price(symbol)
    if condition == "above" and now >= level:
        raise OrderRejected(
            f"{symbol} is already at or above {fmt_money(level)} ({fmt_money(now)} now)."
        )
    if condition == "below" and now <= level:
        raise OrderRejected(
            f"{symbol} is already at or below {fmt_money(level)} ({fmt_money(now)} now)."
        )
    return symbol, condition, level


def create_alert(conn: sqlite3.Connection, market: Market, user_id: str, ticker, condition, price):
    """Store a checked alert for this visitor (up to MAX_ACTIVE_ALERTS active)."""
    symbol, condition, level = check_alert(market, ticker, condition, price)
    with transaction(conn):
        active = conn.execute(
            "SELECT COUNT(*) FROM alerts WHERE user_id = ? AND status = 'active'", (user_id,)
        ).fetchone()[0]
        if active >= MAX_ACTIVE_ALERTS:
            raise OrderRejected(f"You can have up to {MAX_ACTIVE_ALERTS} alerts. Delete one first.")
        cur = conn.execute(
            "INSERT INTO alerts (user_id, ticker, condition, price, status, created_at) "
            "VALUES (?, ?, ?, ?, 'active', ?)",
            (user_id, symbol, condition, float(level), now_iso()),
        )
    row = conn.execute("SELECT * FROM alerts WHERE id = ?", (cur.lastrowid,)).fetchone()
    return alert_view(row)


def list_alerts(conn: sqlite3.Connection, user_id: str) -> list[dict]:
    """Active alerts first, then triggered ones (newest first)."""
    rows = conn.execute(
        "SELECT * FROM alerts WHERE user_id = ? "
        "ORDER BY status = 'triggered', COALESCE(triggered_at, created_at) DESC, id DESC LIMIT 100",
        (user_id,),
    ).fetchall()
    return [alert_view(r) for r in rows]


def active_alerts(conn: sqlite3.Connection, user_id: str) -> list[dict]:
    """This visitor's alerts that haven't triggered yet."""
    return [a for a in list_alerts(conn, user_id) if a["status"] == "active"]


def delete_alert(conn: sqlite3.Connection, user_id: str, alert_id: int) -> None:
    """Delete one of this visitor's alerts."""
    cur = conn.execute("DELETE FROM alerts WHERE id = ? AND user_id = ?", (alert_id, user_id))
    if cur.rowcount != 1:
        raise NotFound("That alert wasn't found.")


# --- notifications -----------------------------------------------------------------------------


def notify(conn: sqlite3.Connection, user_id: str, kind: str, message: str) -> dict:
    """Queue a message for one visitor's screen (sent once over the price stream)."""
    cur = conn.execute(
        "INSERT INTO notifications (user_id, kind, message, created_at) VALUES (?, ?, ?, ?)",
        (user_id, kind, message, now_iso()),
    )
    return {"id": cur.lastrowid, "user_id": user_id, "kind": kind, "message": message}


def take_notifications(conn: sqlite3.Connection, user_id: str) -> list[dict]:
    """This visitor's undelivered notifications, oldest first, marked delivered."""
    with transaction(conn):
        rows = conn.execute(
            "SELECT id, kind, message, created_at FROM notifications "
            "WHERE user_id = ? AND delivered = 0 ORDER BY id LIMIT 20",
            (user_id,),
        ).fetchall()
        if rows:
            marks = ",".join("?" * len(rows))
            conn.execute(
                f"UPDATE notifications SET delivered = 1 WHERE user_id = ? AND id IN ({marks})",
                (user_id, *[r["id"] for r in rows]),
            )
    return [
        {"id": r["id"], "kind": r["kind"], "message": r["message"], "time": r["created_at"]}
        for r in rows
    ]


# --- checking open orders and alerts on every tick ---------------------------------------------


def _trigger(row: sqlite3.Row, price: Decimal) -> tuple[Decimal | None, bool]:
    """Returns (fill price or None, triggered now) for one open order at the current price."""
    side, kind = row["side"], row["order_type"]
    limit = None if row["limit_price"] is None else cents(row["limit_price"])
    stop = None if row["stop_price"] is None else cents(row["stop_price"])
    if kind == "limit":
        crossed = price <= limit if side == "buy" else price >= limit
        return (limit if crossed else None), False
    if kind == "stop":
        crossed = price >= stop if side == "buy" else price <= stop
        return (stop if crossed else None), False
    # stop-limit: the stop turns it into a limit order. On the tick the stop is reached, it
    # fills at the stop if the price is still within the limit; otherwise it waits as a limit.
    triggered = bool(row["triggered"])
    newly = False
    if not triggered:
        reached = price >= stop if side == "buy" else price <= stop
        if not reached:
            return None, False
        triggered = newly = True
    within = price <= limit if side == "buy" else price >= limit
    if not within:
        return None, newly
    return (stop if newly else limit), newly


def process(conn: sqlite3.Connection, market: Market) -> list[dict]:
    """Check every open order and active alert against current prices. Returns notifications."""
    prices = market.prices()
    notices: list[dict] = []
    for row in conn.execute("SELECT * FROM orders WHERE status = 'open' ORDER BY id").fetchall():
        price = prices.get(row["ticker"])
        if price is None:
            continue
        fill_price, newly = _trigger(row, price)
        if fill_price is None:
            if newly:
                conn.execute(
                    "UPDATE orders SET triggered = 1, updated_at = ? "
                    "WHERE id = ? AND status = 'open'",
                    (now_iso(), row["id"]),
                )
            continue
        notice = _fill_open(conn, market, row["id"], fill_price)
        if notice:
            notices.append(notice)
    for row in conn.execute("SELECT * FROM alerts WHERE status = 'active' ORDER BY id").fetchall():
        price = prices.get(row["ticker"])
        level = cents(row["price"])
        if price is None:
            continue
        hit = price >= level if row["condition"] == "above" else price <= level
        if not hit:
            continue
        with transaction(conn):
            cur = conn.execute(
                "UPDATE alerts SET status = 'triggered', triggered_price = ?, triggered_at = ? "
                "WHERE id = ? AND status = 'active'",
                (float(price), now_iso(), row["id"]),
            )
            if cur.rowcount == 1:  # triggers once, even if two checks overlap
                message = (
                    f"Price alert: {row['ticker']} is {row['condition']} {fmt_money(level)} "
                    f"({fmt_money(price)} now, simulated)."
                )
                notices.append(notify(conn, row["user_id"], "alert", message))
    for notice in notices:
        logger.info("notice %s for a visitor: %s", notice["kind"], notice["message"])
    return notices


def _fill_open(conn: sqlite3.Connection, market: Market, order_id: int, price: Decimal):
    """Fill one open order at `price` after Risk runs again, or mark it failed with the reason."""
    with transaction(conn):
        row = conn.execute(
            "SELECT * FROM orders WHERE id = ? AND status = 'open'", (order_id,)
        ).fetchone()
        if row is None:  # cancelled or filled meanwhile
            return None
        user_id, ticker, side = row["user_id"], row["ticker"], row["side"]
        qty = shares(row["quantity"])
        kind = TYPE_NAMES.get(row["order_type"], row["order_type"])
        holdings = load_holdings(conn, user_id)
        reason = risk.check_fill(side, ticker, qty, price, holdings, market.prices())
        now = now_iso()
        if reason is not None:
            conn.execute(
                "UPDATE orders SET status = 'failed', reason = ?, price = ?, updated_at = ? "
                "WHERE id = ?",
                (f"Risk check at the fill: {reason}", float(price), now, order_id),
            )
            message = (
                f"Your {kind} order to {side} {fmt_shares(qty)} {ticker} reached "
                f"{fmt_money(price)} but didn't fill. {reason}"
            )
            return notify(conn, user_id, "order_failed", message)
        cost, realized = apply_fill(conn, user_id, ticker, side, qty, price, holdings)
        conn.execute(
            "UPDATE orders SET status = 'filled', price = ?, cost = ?, realized_pnl = ?, "
            "triggered = 1, updated_at = ? WHERE id = ?",
            (
                float(price),
                float(cost),
                None if realized is None else float(realized),
                now,
                order_id,
            ),
        )
        verb = "Bought" if side == "buy" else "Sold"
        message = (
            f"Your {kind} order filled: {verb.lower()} {fmt_shares(qty)} {ticker} at "
            f"{fmt_money(price)} ({fmt_money(cost)})."
        )
        return notify(conn, user_id, "order_filled", message)
