"""SQLite storage. Every table has a user_id and every query filters by it, except two
count-only tables for the owner's Operations view (limit_hits, ops_attempts), which hold no
visitor data."""

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

from fastapi import Depends

from app.settings import Settings, get_settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id         TEXT PRIMARY KEY,
    cash            REAL NOT NULL,
    created_at      TEXT NOT NULL,
    acknowledged_at TEXT,
    auto_execute    INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS positions (
    user_id  TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    ticker   TEXT NOT NULL,
    quantity REAL NOT NULL,
    avg_cost REAL NOT NULL,
    PRIMARY KEY (user_id, ticker)
);
CREATE TABLE IF NOT EXISTS orders (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    ticker       TEXT NOT NULL,
    side         TEXT NOT NULL,
    quantity     REAL,
    amount       REAL,
    price        REAL,
    cost         REAL,
    realized_pnl REAL,
    status       TEXT NOT NULL,
    reason       TEXT,
    created_at   TEXT NOT NULL,
    order_type   TEXT NOT NULL DEFAULT 'market',
    limit_price  REAL,
    stop_price   REAL,
    triggered    INTEGER NOT NULL DEFAULT 0,
    updated_at   TEXT
);
CREATE INDEX IF NOT EXISTS orders_user_time ON orders (user_id, created_at);
CREATE INDEX IF NOT EXISTS orders_status ON orders (status);
-- One row per order placed (filled, rejected or left open), for the trades-an-hour limit.
-- Kept apart from orders so that Reset, which clears the order history, can't clear the count.
CREATE TABLE IF NOT EXISTS trade_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS trade_log_user_time ON trade_log (user_id, created_at);
CREATE TABLE IF NOT EXISTS watchlist (
    user_id  TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    ticker   TEXT NOT NULL,
    added_at TEXT NOT NULL,
    PRIMARY KEY (user_id, ticker)
);
-- One row per message to Copper: the reply and the audit ("Why did Copper do that?").
-- `address` is a keyed hash of the visitor's IP address, for the per-address limit.
CREATE TABLE IF NOT EXISTS copper_turns (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id           TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    address           TEXT NOT NULL,
    message           TEXT NOT NULL,
    reply             TEXT,
    status            TEXT NOT NULL,
    fallback          TEXT,
    model             TEXT,
    provider          TEXT,
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd          REAL NOT NULL DEFAULT 0,
    seconds           REAL NOT NULL DEFAULT 0,
    audit             TEXT,
    created_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS copper_turns_user_time ON copper_turns (user_id, created_at);
CREATE INDEX IF NOT EXISTS copper_turns_address_time ON copper_turns (address, created_at);
-- Every proposal becomes an order card: proposed, then approved, declined or failed.
CREATE TABLE IF NOT EXISTS order_cards (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    turn_id    INTEGER NOT NULL REFERENCES copper_turns(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL,
    ticker     TEXT NOT NULL,
    card       TEXT NOT NULL,
    status     TEXT NOT NULL,
    reason     TEXT,
    order_id   INTEGER,
    auto       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS order_cards_user_turn ON order_cards (user_id, turn_id);
-- Price alerts: active until the price crosses the level once, then triggered.
CREATE TABLE IF NOT EXISTS alerts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    ticker          TEXT NOT NULL,
    condition       TEXT NOT NULL,
    price           REAL NOT NULL,
    status          TEXT NOT NULL,
    triggered_price REAL,
    created_at      TEXT NOT NULL,
    triggered_at    TEXT
);
CREATE INDEX IF NOT EXISTS alerts_user ON alerts (user_id);
CREATE INDEX IF NOT EXISTS alerts_status ON alerts (status);
-- Messages for the visitor's screen (alert triggered, order filled or failed), sent once
-- over the price stream as a toast and a screen-reader announcement.
CREATE TABLE IF NOT EXISTS notifications (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    kind       TEXT NOT NULL,
    message    TEXT NOT NULL,
    delivered  INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS notifications_user ON notifications (user_id, delivered);
-- Support cases: a reference like CL-2611-0042, routed to a team member; a simulated team
-- reply arrives after a short delay (reply_due_at) and is labelled simulated.
CREATE TABLE IF NOT EXISTS support_cases (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    reference    TEXT,
    topic        TEXT NOT NULL,
    description  TEXT NOT NULL,
    status       TEXT NOT NULL,
    team_member  TEXT NOT NULL,
    via          TEXT NOT NULL,
    reply        TEXT,
    reply_due_at TEXT NOT NULL,
    replied_at   TEXT,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS support_cases_user ON support_cases (user_id);
CREATE INDEX IF NOT EXISTS support_cases_due ON support_cases (status, reply_due_at);
CREATE TABLE IF NOT EXISTS callbacks (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    reference      TEXT,
    name           TEXT NOT NULL,
    preferred_time TEXT NOT NULL,
    topic          TEXT NOT NULL,
    team_member    TEXT NOT NULL,
    via            TEXT NOT NULL,
    status         TEXT NOT NULL,
    created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS callbacks_user ON callbacks (user_id);
-- One row per message to Copperline Support, with its audit (like copper_turns).
CREATE TABLE IF NOT EXISTS support_turns (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id           TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    address           TEXT NOT NULL,
    message           TEXT NOT NULL,
    reply             TEXT,
    status            TEXT NOT NULL,
    fallback          TEXT,
    model             TEXT,
    provider          TEXT,
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd          REAL NOT NULL DEFAULT 0,
    seconds           REAL NOT NULL DEFAULT 0,
    actions           TEXT,
    audit             TEXT,
    created_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS support_turns_user_time ON support_turns (user_id, created_at);
CREATE INDEX IF NOT EXISTS support_turns_address_time ON support_turns (address, created_at);
-- Limits reached (Copper messages, the per-address backstop, trades an hour), for the
-- Operations view's totals. No user_id: only counts are ever shown.
CREATE TABLE IF NOT EXISTS limit_hits (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL,
    created_at TEXT NOT NULL
);
-- Passcode tries for the Operations view, per keyed hash of the address (5 an hour).
CREATE TABLE IF NOT EXISTS ops_attempts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    address    TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ops_attempts_address ON ops_attempts (address, created_at);
"""

# Columns added after a table was first created: (table, column, definition).
MIGRATIONS = (
    ("users", "acknowledged_at", "TEXT"),
    ("users", "auto_execute", "INTEGER NOT NULL DEFAULT 0"),
    ("orders", "order_type", "TEXT NOT NULL DEFAULT 'market'"),
    ("orders", "limit_price", "REAL"),
    ("orders", "stop_price", "REAL"),
    ("orders", "triggered", "INTEGER NOT NULL DEFAULT 0"),
    ("orders", "updated_at", "TEXT"),
    # Who started an order: "manual" (the visitor), "copper" (a card the visitor approved) or
    # "auto" (auto-execute). A limit or stop order keeps the source of whoever placed it.
    ("orders", "source", "TEXT NOT NULL DEFAULT 'manual'"),
    ("users", "reset_at", "TEXT"),
    # The trade a Copper reply offered (JSON), passed to the next turn as last_suggestion.
    ("copper_turns", "suggestion", "TEXT"),
    # The SHA-256 of the full assembled prompt sent to the AI, and the prompt version.
    ("copper_turns", "prompt_hash", "TEXT"),
    ("copper_turns", "prompt_version", "TEXT"),
    ("support_turns", "prompt_hash", "TEXT"),
    ("support_turns", "prompt_version", "TEXT"),
)


def record_limit_hit(conn: sqlite3.Connection, kind: str) -> None:
    """Count a limit reached (for the Operations view; nothing about the visitor is kept)."""
    conn.execute("INSERT INTO limit_hits (kind, created_at) VALUES (?, ?)", (kind, now_iso()))


_initialised: set[str] = set()
_init_lock = threading.Lock()


# Every timestamp is stored as UTC text in one fixed format, so comparing the text orders the
# times correctly (created_at >= ago(hours=1) works in plain SQL).
ISO_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"


def iso(dt: datetime) -> str:
    """A datetime as stored text (UTC)."""
    return dt.astimezone(UTC).strftime(ISO_FORMAT)


def now_iso() -> str:
    """The current time as stored text."""
    return iso(datetime.now(UTC))


def ago(**delta: float) -> str:
    """A time in the past as stored text, e.g. ago(hours=1)."""
    return iso(datetime.now(UTC) - timedelta(**delta))


def parse_iso(text: str) -> datetime:
    """Stored text back to an aware UTC datetime."""
    return datetime.strptime(text, ISO_FORMAT).replace(tzinfo=UTC)


def connect(db_path: str) -> sqlite3.Connection:
    """Open the database (creating the schema and running migrations once per file)."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Autocommit mode; writes use `transaction` for explicit, immediate locking.
    conn = sqlite3.connect(path, timeout=10, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    key = str(path.resolve())
    with _init_lock:
        if key not in _initialised:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA)
            _migrate(conn)
            _initialised.add(key)
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    """Add columns introduced after a table was first created."""
    for table, column, definition in MIGRATIONS:
        columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column not in columns:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """BEGIN IMMEDIATE ... COMMIT, rolling back on any error."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def get_db(settings: Annotated[Settings, Depends(get_settings)]) -> Iterator[sqlite3.Connection]:
    """One connection per request (a FastAPI dependency), closed afterwards."""
    conn = connect(settings.db_path)
    try:
        yield conn
    finally:
        conn.close()
