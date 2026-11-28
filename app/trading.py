"""Trading engine: market buy and sell at the current simulated price.

Orders are by shares or dollar amount; fractional shares are allowed to 4 decimal places.
Risk runs before every fill, inside one database transaction. Every order placed (filled,
rejected or left open by app/orders.py) counts against the hourly trade limit.
"""

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from app import metrics, risk
from app.db import ago, iso, now_iso, transaction
from app.market import Market
from app.money import cents, dec, fmt_money, shares
from app.portfolio import load_holdings
from app.tickers import normalize

# The default hourly trade limit; the TRADES_PER_HOUR setting (same default) is passed in by
# the API, so this only applies where no setting is given (scripts and the evaluation).
TRADES_PER_HOUR = 40


class OrderRejected(Exception):
    """An order that can't be placed, with a plain reason and HTTP status."""

    def __init__(self, reason: str, status_code: int = 400):
        """Keep the plain reason and the HTTP status (429 at the trade limit)."""
        super().__init__(reason)
        self.reason = reason
        self.status_code = status_code


@dataclass(frozen=True)
class Fill:
    """A filled market order."""

    order_id: int
    ticker: str
    side: str
    quantity: Decimal
    price: Decimal
    cost: Decimal
    realized_pnl: Decimal | None

    def as_dict(self) -> dict:
        """The fill as JSON."""
        return {
            "id": self.order_id,
            "ticker": self.ticker,
            "side": self.side,
            "type": "market",
            "quantity": float(self.quantity),
            "price": float(self.price),
            "total": float(self.cost),
            "realized_pnl": None if self.realized_pnl is None else float(self.realized_pnl),
            "status": "filled",
        }


def _trades_this_hour(conn: sqlite3.Connection, user_id: str) -> int:
    """How many orders this visitor placed in the last hour (from the trade log)."""
    return conn.execute(
        "SELECT COUNT(*) FROM trade_log WHERE user_id = ? AND created_at >= ?",
        (user_id, ago(hours=1)),
    ).fetchone()[0]


def trades_left(conn: sqlite3.Connection, user_id: str, limit: int | None = None) -> int:
    """Orders this visitor can still place this hour."""
    return max(0, (limit or TRADES_PER_HOUR) - _trades_this_hour(conn, user_id))


def count_trade(conn: sqlite3.Connection, user_id: str, limit: int | None = None) -> None:
    """Count one order against the hourly trade limit (TRADES_PER_HOUR setting, default 40),
    or reject it if the limit is reached.

    Call inside the order's transaction. The count comes from trade_log, which Reset leaves
    alone, so resetting a portfolio doesn't reset the limit.
    """
    limit = limit or TRADES_PER_HOUR
    if _trades_this_hour(conn, user_id) >= limit:
        raise OrderRejected(
            f"You've reached the limit of {limit} trades an hour. Please try again later.",
            status_code=429,
        )
    conn.execute("INSERT INTO trade_log (user_id, created_at) VALUES (?, ?)", (user_id, now_iso()))


def place_market_order(
    conn: sqlite3.Connection,
    market: Market,
    user_id: str,
    ticker: str,
    side: str,
    quantity: Decimal | None = None,
    amount: Decimal | None = None,
    max_cost: Decimal | None = None,
    trades_per_hour: int | None = None,
) -> Fill:
    """`max_cost` caps the order's value at the fill price (auto-execute's per-order cap).
    `trades_per_hour` is the TRADES_PER_HOUR setting (default 40)."""
    ticker, side = normalize(ticker), side.strip().lower()

    with transaction(conn):
        count_trade(conn, user_id, trades_per_hour)
        reason = risk.check_request(side, ticker, quantity, amount)
        price = qty = None
        if reason is None:
            price = market.price(ticker)
            qty = shares(quantity) if quantity is not None else shares(dec(amount) / price)
            holdings = load_holdings(conn, user_id)
            reason = risk.check_fill(side, ticker, qty, price, holdings, market.prices())
            if reason is None and max_cost is not None and cents(qty * price) > max_cost:
                reason = f"Over the auto-execute cap of {fmt_money(max_cost)} per order."

        if reason is not None:
            _record(conn, user_id, ticker, side, qty, amount, price, None, None, "rejected", reason)
            # Commit the rejection record, then report it.
        else:
            fill = _fill(conn, user_id, ticker, side, qty, amount, price, holdings)

    if reason is not None:
        raise OrderRejected(reason)
    return fill


def _fill(conn, user_id, ticker, side, qty, amount, price, holdings) -> Fill:
    """Move the cash and shares for a market fill and record the order."""
    cost, realized = apply_fill(conn, user_id, ticker, side, qty, price, holdings)
    order_id = _record(
        conn, user_id, ticker, side, qty, amount, price, cost, realized, "filled", None
    )
    return Fill(order_id, ticker, side, qty, price, cost, realized)


def apply_fill(conn, user_id, ticker, side, qty, price, holdings) -> tuple[Decimal, Decimal | None]:
    """Move the cash and shares for a fill that Risk has passed. Returns (cost, realised P&L).

    Call inside a transaction, with holdings loaded in that same transaction.
    """
    cost = cents(qty * price)
    held = next((p for p in holdings.positions if p.ticker == ticker), None)
    realized = None

    if side == "buy":
        new_cash = holdings.cash - cost
        if held:
            new_qty = held.quantity + qty
            new_avg = (held.quantity * held.avg_cost + qty * price) / new_qty
        else:
            new_qty, new_avg = qty, price
        conn.execute(
            "INSERT INTO positions (user_id, ticker, quantity, avg_cost) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (user_id, ticker) DO UPDATE SET "
            "quantity = excluded.quantity, avg_cost = excluded.avg_cost",
            (user_id, ticker, float(new_qty), float(new_avg.quantize(Decimal("0.000001")))),
        )
    else:
        new_cash = holdings.cash + cost
        realized = cents(qty * (price - held.avg_cost))
        remaining = held.quantity - qty
        if remaining == 0:
            conn.execute(
                "DELETE FROM positions WHERE user_id = ? AND ticker = ?", (user_id, ticker)
            )
        else:
            conn.execute(
                "UPDATE positions SET quantity = ? WHERE user_id = ? AND ticker = ?",
                (float(remaining), user_id, ticker),
            )

    conn.execute("UPDATE users SET cash = ? WHERE user_id = ?", (float(cents(new_cash)), user_id))
    return cost, realized


def _record(conn, user_id, ticker, side, qty, amount, price, cost, realized, status, reason):
    """Store an order row (filled or rejected) and return its id."""

    def f(x):
        """A number as a float for SQLite (None stays None)."""
        return None if x is None else float(x)

    cur = conn.execute(
        "INSERT INTO orders (user_id, ticker, side, quantity, amount, price, cost, "
        "realized_pnl, status, reason, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            user_id,
            ticker[:12],
            side[:8],
            f(qty),
            f(amount),
            f(price),
            f(cost),
            f(realized),
            status,
            reason,
            now_iso(),
        ),
    )
    return cur.lastrowid


SOURCES = ("manual", "copper", "auto")


def mark_source(conn: sqlite3.Connection, user_id: str, order_id: int, source: str) -> None:
    """Record who started an order: a card the visitor approved ("copper") or auto-execute."""
    if source not in SOURCES:
        raise ValueError(f"Unknown order source: {source}")
    conn.execute(
        "UPDATE orders SET source = ? WHERE id = ? AND user_id = ?", (source, order_id, user_id)
    )


def todays_trades(
    conn: sqlite3.Connection, user_id: str, since: float
) -> dict[str, metrics.TodaysTrades]:
    """Net shares and net cash per ticker from this visitor's fills since `since` (unix seconds),
    for day change: buys add shares and cash spent, sales take them away."""
    totals: dict[str, list[Decimal]] = {}
    for r in conn.execute(
        "SELECT ticker, side, quantity, cost FROM orders WHERE user_id = ? AND status = 'filled' "
        "AND COALESCE(updated_at, created_at) >= ?",
        (user_id, iso(datetime.fromtimestamp(since, UTC))),
    ):
        sign = Decimal(1) if r["side"] == "buy" else Decimal(-1)
        shares_, cash = totals.setdefault(r["ticker"], [Decimal(0), Decimal(0)])
        totals[r["ticker"]] = [shares_ + sign * dec(r["quantity"]), cash + sign * dec(r["cost"])]
    return {t: metrics.TodaysTrades(shares=s, cash=c) for t, (s, c) in totals.items()}


def portfolio_metrics(conn: sqlite3.Connection, market: Market, user_id: str):
    """This visitor's portfolio figures at current prices, with today's change counted from the
    open for shares held then and from the purchase price for shares bought today."""
    return metrics.compute(
        load_holdings(conn, user_id),
        market.prices(),
        market.opens(),
        todays_trades(conn, user_id, market.day_started()),
    )


def recent_fills(conn: sqlite3.Connection, user_id: str, limit: int = 100) -> list[dict]:
    """This visitor's fills, newest first."""
    rows = conn.execute(
        "SELECT id, ticker, side, quantity, price, cost, realized_pnl, created_at, order_type, "
        "updated_at FROM orders "
        "WHERE user_id = ? AND status = 'filled' ORDER BY id DESC LIMIT ?",
        (user_id, limit),
    ).fetchall()
    return [
        {
            "id": r["id"],
            "ticker": r["ticker"],
            "side": r["side"],
            "type": r["order_type"] or "market",
            "quantity": r["quantity"],
            "price": r["price"],
            "total": r["cost"],
            "realized_pnl": r["realized_pnl"],
            "time": r["updated_at"] or r["created_at"],
        }
        for r in rows
    ]
