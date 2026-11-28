"""Demo limits for the public site, counted on the server (values from settings).

- Copper and Copperline Support: messages per visitor per hour (each agent separately).
- AI messages per network address per hour, across both agents (the backstop against many
  guest sessions from one network).
- Trades per visitor per hour (app/trading.py counts them from the trade log).
- A daily AI budget: once today's estimated AI spend (the cost OpenRouter reports for each
  call, logged on every turn) reaches DAILY_AI_BUDGET_USD, both agents switch to their scripted
  assistants until midnight UTC ("demo-saver mode").

Only counts are read here; nothing about another visitor is returned.
"""

import sqlite3
from datetime import UTC, datetime

from app.db import ago, iso, now_iso, transaction
from app.settings import Settings

AI_TABLES = ("copper_turns", "support_turns")
SAVER_COPPER = "Copper is in demo-saver mode for the rest of the day; simple requests still work."
SAVER_SUPPORT = (
    "Copperline Support is in demo-saver mode for the rest of the day; simple questions still work."
)
CLOSE_TO_LIMIT = 3  # show "N messages left this hour" from here down


class Limited(Exception):
    """A message limit was reached. `kind` names it for the Operations view's totals."""

    def __init__(self, message: str, kind: str):
        """Keep the message for the visitor and the kind for the totals."""
        super().__init__(message)
        self.message = message
        self.kind = kind  # copper_visitor, support_visitor or ai_address


def hour_ago() -> str:
    """One hour ago, as stored text."""
    return ago(hours=1)


def today_start() -> str:
    """Midnight UTC today, when the daily budget starts again."""
    return iso(datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0))


def reserve_turn(
    conn: sqlite3.Connection,
    table: str,
    user_id: str,
    address: str,
    message: str,
    *,
    per_visitor: int,
    per_address: int,
    over_visitor: str,
    agent: str,
) -> int:
    """Check this agent's per-visitor limit and the shared per-address limit, then reserve a
    'pending' turn row. Both checks and the insert happen in one immediate transaction, so two
    messages sent at once can't both slip under a limit. Raises Limited."""
    if table not in AI_TABLES:
        raise ValueError(table)
    since = hour_ago()
    with transaction(conn):
        if visitor_messages(conn, table, user_id) >= per_visitor:
            raise Limited(over_visitor, kind=f"{table.split('_')[0]}_visitor")
        if address_messages(conn, address, since) >= per_address:
            raise Limited(
                f"{agent} has had too many messages from your network this hour. Please try "
                "again later; trading, cases and callbacks still work.",
                kind="ai_address",
            )
        cur = conn.execute(
            f"INSERT INTO {table} (user_id, address, message, status, created_at) "  # noqa: S608
            "VALUES (?, ?, ?, 'pending', ?)",
            (user_id, address, message, now_iso()),
        )
    return cur.lastrowid


def address_messages(conn: sqlite3.Connection, address: str, since: str | None = None) -> int:
    """AI messages (Copper and Support together) from one network address in the last hour."""
    since = since or hour_ago()
    return sum(
        conn.execute(
            f"SELECT COUNT(*) FROM {table} WHERE address = ? AND created_at >= ?",  # noqa: S608
            (address, since),
        ).fetchone()[0]
        for table in AI_TABLES
    )


def visitor_messages(conn: sqlite3.Connection, table: str, user_id: str) -> int:
    """This visitor's messages to one agent in the last hour."""
    if table not in AI_TABLES:
        raise ValueError(table)
    return conn.execute(
        f"SELECT COUNT(*) FROM {table} WHERE user_id = ? AND created_at >= ?",  # noqa: S608
        (user_id, hour_ago()),
    ).fetchone()[0]


def remaining(conn: sqlite3.Connection, table: str, user_id: str, per_hour: int) -> int:
    """Messages this visitor has left this hour with one agent."""
    return max(0, per_hour - visitor_messages(conn, table, user_id))


def todays_ai_spend(conn: sqlite3.Connection) -> float:
    """Today's estimated AI spend in US dollars (UTC day), from the per-call cost logged."""
    since = today_start()
    return round(
        sum(
            conn.execute(
                f"SELECT COALESCE(SUM(cost_usd), 0) FROM {table} WHERE created_at >= ?",  # noqa: S608
                (since,),
            ).fetchone()[0]
            for table in AI_TABLES
        ),
        6,
    )


def saver_mode(conn: sqlite3.Connection, settings: Settings) -> bool:
    """True once today's AI spend has reached the daily budget (0 turns the budget off)."""
    budget = settings.daily_ai_budget_usd
    return budget > 0 and todays_ai_spend(conn) >= budget


def summary(conn: sqlite3.Connection, settings: Settings, user_id: str) -> dict:
    """What a visitor has left, for the screen to show when they get close."""
    from app.trading import trades_left

    return {
        "copper_left": remaining(conn, "copper_turns", user_id, settings.copper_messages_per_hour),
        "copper_per_hour": settings.copper_messages_per_hour,
        "support_left": remaining(
            conn, "support_turns", user_id, settings.support_messages_per_hour
        ),
        "support_per_hour": settings.support_messages_per_hour,
        "trades_left": trades_left(conn, user_id, settings.trades_per_hour),
        "trades_per_hour": settings.trades_per_hour,
        "saver_mode": saver_mode(conn, settings),
        "close_to_limit": CLOSE_TO_LIMIT,
    }
