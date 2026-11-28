"""Guest users, holdings, watchlists and reset. Every query filters by user_id."""

import secrets
import sqlite3
from decimal import Decimal

from app.db import now_iso, transaction
from app.metrics import Holdings, Position
from app.money import dec
from app.tickers import DEFAULT_WATCHLIST

STARTING_CASH = Decimal("10000.00")


def create_user(conn: sqlite3.Connection) -> str:
    """A new guest visitor with $10,000 cash and the default watchlist."""
    user_id = secrets.token_urlsafe(18)
    with transaction(conn):
        conn.execute(
            "INSERT INTO users (user_id, cash, created_at) VALUES (?, ?, ?)",
            (user_id, float(STARTING_CASH), now_iso()),
        )
        _add_default_watchlist(conn, user_id)
    return user_id


def _add_default_watchlist(conn: sqlite3.Connection, user_id: str) -> None:
    """Give a visitor the default watchlist."""
    conn.executemany(
        "INSERT INTO watchlist (user_id, ticker, added_at) VALUES (?, ?, ?)",
        [(user_id, t, now_iso()) for t in DEFAULT_WATCHLIST],
    )


def user_exists(conn: sqlite3.Connection, user_id: str) -> bool:
    """True if the visitor exists (an old cookie may outlive its database)."""
    row = conn.execute("SELECT 1 FROM users WHERE user_id = ?", (user_id,)).fetchone()
    return row is not None


def acknowledged(conn: sqlite3.Connection, user_id: str) -> bool:
    """True once the visitor has read the first-visit card."""
    row = conn.execute("SELECT acknowledged_at FROM users WHERE user_id = ?", (user_id,)).fetchone()
    return bool(row and row["acknowledged_at"])


def acknowledge(conn: sqlite3.Connection, user_id: str) -> None:
    """Remember that this visitor has read the first-visit demo notice."""
    conn.execute(
        "UPDATE users SET acknowledged_at = COALESCE(acknowledged_at, ?) WHERE user_id = ?",
        (now_iso(), user_id),
    )


def load_holdings(conn: sqlite3.Connection, user_id: str) -> Holdings:
    """This visitor's cash and positions, as Decimals."""
    cash = conn.execute("SELECT cash FROM users WHERE user_id = ?", (user_id,)).fetchone()["cash"]
    rows = conn.execute(
        "SELECT ticker, quantity, avg_cost FROM positions WHERE user_id = ? ORDER BY ticker",
        (user_id,),
    ).fetchall()
    positions = tuple(Position(r["ticker"], dec(r["quantity"]), dec(r["avg_cost"])) for r in rows)
    return Holdings(cash=dec(cash), positions=positions)


def watchlist(conn: sqlite3.Connection, user_id: str) -> list[str]:
    """This visitor's watchlist, in the order the tickers were added."""
    rows = conn.execute(
        "SELECT ticker FROM watchlist WHERE user_id = ? ORDER BY added_at, rowid", (user_id,)
    ).fetchall()
    return [r["ticker"] for r in rows]


def add_to_watchlist(conn: sqlite3.Connection, user_id: str, ticker: str) -> bool:
    """Add a ticker; returns False if it was already there (no duplicate is made)."""
    cur = conn.execute(
        "INSERT OR IGNORE INTO watchlist (user_id, ticker, added_at) VALUES (?, ?, ?)",
        (user_id, ticker, now_iso()),
    )
    return cur.rowcount == 1


def remove_from_watchlist(conn: sqlite3.Connection, user_id: str, ticker: str) -> bool:
    """Remove a ticker; returns False if it wasn't there."""
    cur = conn.execute("DELETE FROM watchlist WHERE user_id = ? AND ticker = ?", (user_id, ticker))
    return cur.rowcount == 1


def reset(conn: sqlite3.Connection, user_id: str) -> None:
    """Back to $10,000 cash, no positions, orders (open or past) or alerts, and the default
    watchlist. The trade log stays, so the trades-an-hour limit carries on counting."""
    with transaction(conn):
        conn.execute("DELETE FROM positions WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM orders WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM alerts WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM notifications WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM watchlist WHERE user_id = ?", (user_id,))
        # reset_at starts the performance history afresh (Analytics: "All").
        conn.execute(
            "UPDATE users SET cash = ?, reset_at = ? WHERE user_id = ?",
            (float(STARTING_CASH), now_iso(), user_id),
        )
        _add_default_watchlist(conn, user_id)


def started_at(conn: sqlite3.Connection, user_id: str) -> str:
    """When this visitor's current portfolio began: created, or last reset (ISO, UTC)."""
    row = conn.execute(
        "SELECT created_at, reset_at FROM users WHERE user_id = ?", (user_id,)
    ).fetchone()
    return row["reset_at"] or row["created_at"]
