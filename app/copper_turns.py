"""Copper turns: message limits, the stored conversation, order cards and the audit.

Every query filters by user_id. A turn is reserved (status "pending") before the AI call, inside
one transaction with the limit check, so two messages at once can't both slip under a limit.
"""

import hashlib
import hmac
import json
import sqlite3
from dataclasses import dataclass
from decimal import Decimal

from app import limits, orders, portfolio
from app.agents import copper
from app.agents.base import AgentResult, Turn
from app.agents.context import AUTO_MAX_ORDER, AUTO_MAX_PER_MESSAGE
from app.ai.client import AIClient, describe_calls, prompt_lines
from app.db import now_iso, record_limit_hit, transaction
from app.limits import Limited  # noqa: F401  (re-exported: the APIs catch it from here)
from app.market import Market
from app.money import fmt_money, fmt_shares
from app.settings import Settings
from app.trading import OrderRejected, mark_source, place_market_order

TURNS_SHOWN = 40  # turns returned with the panel
MAX_MESSAGE_CHARS = 1000


class CardError(Exception):
    """A card or turn that can't be acted on, with a plain message and HTTP status."""

    def __init__(self, message: str, status_code: int = 400):
        """Keep the plain message and the HTTP status for the API."""
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def address_key(address: str, secret: str) -> str:
    """A keyed hash of the visitor's IP address: enough to count, not to identify."""
    return hmac.new(secret.encode(), address.encode(), hashlib.sha256).hexdigest()[:24]


# --- auto-execute ------------------------------------------------------------------------------


def auto_execute_on(conn: sqlite3.Connection, user_id: str) -> bool:
    """Whether this visitor has auto-execute switched on."""
    row = conn.execute("SELECT auto_execute FROM users WHERE user_id = ?", (user_id,)).fetchone()
    return bool(row and row["auto_execute"])


def set_auto_execute(conn: sqlite3.Connection, user_id: str, on: bool) -> None:
    """Switch auto-execute on or off for this visitor."""
    conn.execute("UPDATE users SET auto_execute = ? WHERE user_id = ?", (int(on), user_id))


# --- turns -------------------------------------------------------------------------------------


def start_turn(
    conn: sqlite3.Connection, settings: Settings, user_id: str, address: str, message: str
) -> int:
    """Check Copper's hourly limits (per visitor, and per address across both agents) and
    reserve a turn. Raises Limited when a limit is reached."""
    per_visitor = settings.copper_messages_per_hour
    return limits.reserve_turn(
        conn,
        "copper_turns",
        user_id,
        address,
        message,
        per_visitor=per_visitor,
        per_address=settings.ai_messages_per_address_per_hour,
        over_visitor=f"You've reached the limit of {per_visitor} messages to Copper an hour. "
        "You can still trade with the order ticket; Copper will be back within the hour.",
        agent="Copper",
    )


def history(conn: sqlite3.Connection, user_id: str, before_id: int) -> list[Turn]:
    """The visitor's recent turns, as history for the next message (with suggestions)."""
    rows = conn.execute(
        "SELECT message, reply, suggestion FROM copper_turns "
        "WHERE user_id = ? AND id < ? AND status = 'done' ORDER BY id DESC LIMIT ?",
        (user_id, before_id, copper.HISTORY_TURNS),
    ).fetchall()
    turns: list[Turn] = []
    for row in reversed(rows):
        suggestion = json.loads(row["suggestion"]) if row["suggestion"] else None
        turns += [Turn("user", row["message"]), Turn("assistant", row["reply"] or "", suggestion)]
    return turns


def run_turn(
    conn: sqlite3.Connection,
    market: Market,
    settings: Settings,
    user_id: str,
    address: str,
    message: str,
    client: AIClient | None,
) -> dict:
    """One message to Copper: limits, the agent (AI, or the scripted assistant in demo-saver
    mode or when the AI fails), then store everything."""
    message = " ".join(message.split())[:MAX_MESSAGE_CHARS]
    turn_id = start_turn(conn, settings, user_id, address, message)
    try:
        result = copper.handle_message(
            user_id,
            message,
            history(conn, user_id, turn_id),
            conn=conn,
            market=market,
            engine="ai",
            auto_execute=auto_execute_on(conn, user_id),
            client=client,
            saver=limits.saver_mode(conn, settings),
            trades_per_hour=settings.trades_per_hour,
        )
    except Exception:
        conn.execute("UPDATE copper_turns SET status = 'failed' WHERE id = ?", (turn_id,))
        raise
    finish_turn(conn, user_id, turn_id, result)
    return get_turn(conn, user_id, turn_id)


def finish_turn(conn: sqlite3.Connection, user_id: str, turn_id: int, result: AgentResult):
    """Store the reply, the call figures, the audit and the cards for a turn."""
    calls = result.calls
    served = [c for c in calls if not c.error] or calls
    audit = {
        "context": result.context,
        "calls": [c.as_dict() for c in calls],
        "checks": result.checks,
        "model_proposals": result.model_proposals,
        "refused": result.refused,
        "withheld": result.withheld,
        "fills": result.fills,
        "fallback": result.fallback,
        "auto_execute": result.auto_execute,
        "prompt_hash": result.prompt_hash,
        "prompt_version": result.prompt_version,
    }
    now = now_iso()
    with transaction(conn):
        conn.execute(
            "UPDATE copper_turns SET reply = ?, status = 'done', fallback = ?, model = ?, "
            "provider = ?, prompt_tokens = ?, completion_tokens = ?, cost_usd = ?, seconds = ?, "
            "audit = ?, suggestion = ?, prompt_hash = ?, prompt_version = ? "
            "WHERE id = ? AND user_id = ?",
            (
                result.reply,
                result.fallback,
                served[-1].model if served else None,
                served[-1].provider if served else None,
                sum(c.prompt_tokens for c in calls),
                sum(c.completion_tokens for c in calls),
                round(sum(c.cost_usd for c in calls), 6),
                round(sum(c.seconds for c in calls), 3),
                json.dumps(audit, ensure_ascii=False),
                json.dumps(result.suggestion) if result.suggestion else None,
                result.prompt_hash,
                result.prompt_version,
                turn_id,
                user_id,
            ),
        )
        for card in result.proposals:
            conn.execute(
                "INSERT INTO order_cards (user_id, turn_id, kind, ticker, card, status, reason, "
                "order_id, auto, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    user_id,
                    turn_id,
                    card.kind,
                    card.ticker,
                    json.dumps(card.as_dict()),
                    card.status,
                    card.note if card.status == "failed" else None,
                    (card.fill or {}).get("id"),
                    int(bool(card.auto_executed)),
                    now,
                    now,
                ),
            )


def _card_view(row: sqlite3.Row) -> dict:
    """A stored card as the panel shows it."""
    card = json.loads(row["card"])
    return {
        "id": row["id"],
        "turn_id": row["turn_id"],
        "kind": row["kind"],
        "ticker": row["ticker"],
        "name": card.get("name"),
        "side": card.get("side"),
        "quantity": card.get("quantity"),
        "amount": card.get("amount"),
        "action": card.get("action"),
        "order_type": card.get("order_type", "market"),
        "limit_price": card.get("limit_price"),
        "stop_price": card.get("stop_price"),
        "condition": card.get("condition"),
        "alert_price": card.get("alert_price"),
        "target_order_id": card.get("order_id") if row["kind"] == "cancel" else None,
        "derived": card.get("derived"),
        "estimated_price": card.get("estimated_price"),
        "estimated_total": card.get("estimated_total"),
        "risk_ok": card.get("risk_ok"),
        "risk_reason": card.get("risk_reason"),
        "note": card.get("note"),
        "status": row["status"],
        "reason": row["reason"],
        "order_id": row["order_id"],
        "auto": bool(row["auto"]),
        "simulated": True,
    }


def _turn_view(row: sqlite3.Row, cards: list[dict]) -> dict:
    """A stored turn as the panel shows it."""
    return {
        "id": row["id"],
        "message": row["message"],
        "reply": row["reply"],
        "fallback": bool(row["fallback"]),
        "created_at": row["created_at"],
        "cards": cards,
    }


def _cards_for(conn: sqlite3.Connection, user_id: str, turn_ids: list[int]) -> dict:
    """This visitor's cards for some turns, grouped by turn."""
    by_turn: dict[int, list[dict]] = {t: [] for t in turn_ids}
    if not turn_ids:
        return by_turn
    marks = ",".join("?" * len(turn_ids))
    rows = conn.execute(
        f"SELECT * FROM order_cards WHERE user_id = ? AND turn_id IN ({marks}) ORDER BY id",
        (user_id, *turn_ids),
    ).fetchall()
    for row in rows:
        by_turn[row["turn_id"]].append(_card_view(row))
    return by_turn


def get_turn(conn: sqlite3.Connection, user_id: str, turn_id: int) -> dict:
    """One of this visitor's turns with its cards (404 if it isn't theirs)."""
    row = conn.execute(
        "SELECT * FROM copper_turns WHERE id = ? AND user_id = ?", (turn_id, user_id)
    ).fetchone()
    if row is None:
        raise CardError("That conversation turn wasn't found.", 404)
    return _turn_view(row, _cards_for(conn, user_id, [turn_id])[turn_id])


def list_turns(conn: sqlite3.Connection, user_id: str, limit: int = TURNS_SHOWN) -> list[dict]:
    """This visitor's recent turns with their cards, oldest first."""
    rows = conn.execute(
        "SELECT * FROM copper_turns WHERE user_id = ? AND status = 'done' ORDER BY id DESC LIMIT ?",
        (user_id, limit),
    ).fetchall()
    rows = list(reversed(rows))
    cards = _cards_for(conn, user_id, [r["id"] for r in rows])
    return [_turn_view(r, cards[r["id"]]) for r in rows]


# --- approve and decline -----------------------------------------------------------------------


def _claim(conn: sqlite3.Connection, user_id: str, card_id: int) -> sqlite3.Row:
    """Mark a proposed card as being approved, so a double click can't fill it twice."""
    row = conn.execute(
        "SELECT * FROM order_cards WHERE id = ? AND user_id = ?", (card_id, user_id)
    ).fetchone()
    if row is None:
        raise CardError("That order card wasn't found.", 404)
    cur = conn.execute(
        "UPDATE order_cards SET status = 'approving', updated_at = ? "
        "WHERE id = ? AND user_id = ? AND status = 'proposed'",
        (now_iso(), card_id, user_id),
    )
    if cur.rowcount != 1:
        raise CardError(f"This card is already {row['status']}.", 409)
    return row


def _settle(conn, user_id, card_id, status, reason=None, order_id=None) -> None:
    """Set a card's final status (and its reason or order number)."""
    conn.execute(
        "UPDATE order_cards SET status = ?, reason = ?, order_id = ?, updated_at = ? "
        "WHERE id = ? AND user_id = ?",
        (status, reason, order_id, now_iso(), card_id, user_id),
    )


def _card(conn, user_id, card_id) -> dict:
    """One card as the panel shows it."""
    row = conn.execute(
        "SELECT * FROM order_cards WHERE id = ? AND user_id = ?", (card_id, user_id)
    ).fetchone()
    return _card_view(row)


@dataclass(frozen=True)
class _Approval:
    """What a card handler needs: the visitor, the card and where to put the result."""

    conn: sqlite3.Connection
    market: Market
    user_id: str
    card_id: int
    ticker: str
    card: dict
    trades_per_hour: int | None
    result: dict

    def settle(self, status: str, reason: str | None = None, order_id: int | None = None):
        """Set this card's status."""
        _settle(self.conn, self.user_id, self.card_id, status, reason, order_id)

    def trade_limit_reached(self, exc: OrderRejected) -> CardError:
        """The hourly trade limit: the card goes back to waiting, and the visitor is told."""
        self.settle("proposed")
        record_limit_hit(self.conn, "trades")
        return CardError(exc.reason, 429)


def _approve_market(a: _Approval) -> None:
    """A market order: fills now through the trading engine (Risk runs again)."""
    try:
        fill = place_market_order(
            a.conn,
            a.market,
            a.user_id,
            a.ticker,
            a.card["side"],
            quantity=Decimal(str(a.card["quantity"])),
            trades_per_hour=a.trades_per_hour,
        )
    except OrderRejected as exc:
        if exc.status_code == 429:
            raise a.trade_limit_reached(exc) from exc
        a.settle("failed", exc.reason)
        a.result["message"] = f"Not traded. {exc.reason}"
        return
    mark_source(a.conn, a.user_id, fill.order_id, "copper")
    a.settle("approved", order_id=fill.order_id)
    verb = "Bought" if fill.side == "buy" else "Sold"
    a.result["order"] = fill.as_dict()
    a.result["message"] = (
        f"{verb} {fmt_shares(fill.quantity)} {fill.ticker} at {fmt_money(fill.price)} "
        f"({fmt_money(fill.cost)})."
    )


def _approve_pending(a: _Approval) -> None:
    """A limit, stop or stop-limit order: placed to wait as open (Risk runs again)."""
    a.result["orders_changed"] = True
    try:
        placed = orders.place_order(
            a.conn,
            a.market,
            a.user_id,
            a.ticker,
            a.card["side"],
            a.card["order_type"],
            quantity=Decimal(str(a.card["quantity"])),
            limit_price=a.card.get("limit_price"),
            stop_price=a.card.get("stop_price"),
            trades_per_hour=a.trades_per_hour,
        )
    except OrderRejected as exc:
        if exc.status_code == 429:
            raise a.trade_limit_reached(exc) from exc
        a.settle("failed", exc.reason)
        a.result["message"] = f"Order not placed. {exc.reason}"
        return
    order = placed["order"]
    mark_source(a.conn, a.user_id, order["id"], "copper")
    a.settle("approved", order_id=order["id"])
    a.result["open_order"] = order
    a.result["message"] = (
        f"{order['type_name'].capitalize()} order placed: {order['description']}. "
        "It waits in Orders & alerts until the price gets there."
    )


def _approve_alert(a: _Approval) -> None:
    """A price alert: created now; it notifies once and never trades."""
    a.result["orders_changed"] = True
    try:
        alert = orders.create_alert(
            a.conn, a.market, a.user_id, a.ticker, a.card["condition"], a.card["alert_price"]
        )
    except OrderRejected as exc:
        a.settle("failed", exc.reason)
        a.result["message"] = f"No alert set. {exc.reason}"
        return
    a.settle("approved")
    a.result["alert"] = alert
    a.result["message"] = (
        f"Alert set: {alert['ticker']} {alert['condition']} {fmt_money(alert['price'])}. "
        "It triggers once."
    )


def _approve_cancel(a: _Approval) -> None:
    """Cancel one of the visitor's open orders (it may have filled or gone meanwhile)."""
    a.result["orders_changed"] = True
    try:
        order = orders.cancel_order(a.conn, a.user_id, int(a.card["order_id"]))
    except orders.NotFound as exc:
        a.settle("failed", exc.message)
        a.result["message"] = f"Nothing cancelled. {exc.message}"
        return
    a.settle("approved", order_id=order["id"])
    a.result["message"] = f"Cancelled: {order['description']}."


def _approve_watchlist(a: _Approval) -> None:
    """Add a ticker to the watchlist, or remove one (it may have changed meanwhile)."""
    adding = a.card.get("action") == "add"
    if adding:
        changed = portfolio.add_to_watchlist(a.conn, a.user_id, a.ticker)
        done, why = f"{a.ticker} was added to your watchlist.", "already on your watchlist"
    else:
        changed = portfolio.remove_from_watchlist(a.conn, a.user_id, a.ticker)
        done, why = f"{a.ticker} was removed from your watchlist.", "not on your watchlist"
    a.result["watchlist_changed"] = changed
    if changed:
        a.settle("approved")
        a.result["message"] = done
    else:
        reason = f"Nothing changed: {a.ticker} is {why}."
        a.settle("failed", reason)
        a.result["message"] = reason


def approve_card(
    conn: sqlite3.Connection,
    market: Market,
    user_id: str,
    card_id: int,
    trades_per_hour: int | None = None,
) -> dict:
    """Carry out a card. Trades go through the trading engine, so Risk checks them again."""
    row = _claim(conn, user_id, card_id)
    card = json.loads(row["card"])
    approval = _Approval(
        conn, market, user_id, card_id, row["ticker"], card, trades_per_hour, result={}
    )
    if row["kind"] == "trade":
        pending = card.get("order_type", "market") != "market"
        handler = _approve_pending if pending else _approve_market
    else:
        handler = {
            "alert": _approve_alert,
            "cancel": _approve_cancel,
            "watchlist": _approve_watchlist,
        }[row["kind"]]
    handler(approval)
    return {**approval.result, "card": _card(conn, user_id, card_id)}


def decline_card(conn: sqlite3.Connection, user_id: str, card_id: int) -> dict:
    """Decline a card that's waiting: nothing changes."""
    _claim(conn, user_id, card_id)
    _settle(conn, user_id, card_id, "declined")
    return {"card": _card(conn, user_id, card_id), "message": "Declined. Nothing was changed."}


# --- "Why did Copper do that?" -----------------------------------------------------------------


def _describe_card(card: dict) -> str:
    """A card in words, for the audit."""
    if card["kind"] == "watchlist":
        where = "to" if card["action"] == "add" else "from"
        return f"{card['action'].capitalize()} {card['ticker']} {where} your watchlist"
    if card["kind"] == "alert":
        return (
            f"Alert when {card['ticker']} goes {card['condition']} {fmt_money(card['alert_price'])}"
        )
    if card["kind"] == "cancel":
        return f"Cancel order #{card['target_order_id']} ({card['ticker']})"
    if card.get("order_type", "market") != "market":
        text = orders.describe(
            card["side"],
            card["quantity"],
            card["ticker"],
            card["order_type"],
            card.get("limit_price"),
            card.get("stop_price"),
        )
        return f"{orders.TYPE_NAMES[card['order_type']].capitalize()} order to {text}"
    total = card.get("estimated_total")
    about = f" (about {fmt_money(total)})" if total is not None else ""
    return f"{card['side'].capitalize()} {fmt_shares(card['quantity'])} {card['ticker']}{about}"


def _card_status(card: dict) -> str:
    """A card's status in words, for the audit."""
    status = card["status"]
    if status == "proposed":
        return "waiting for your approval"
    if status == "approved":
        how = "by auto-execute" if card["auto"] else "by you"
        order = f", order #{card['order_id']}" if card.get("order_id") else ""
        return f"approved {how}{order}"
    if status == "declined":
        return "declined by you; nothing changed"
    if status == "failed":
        return f"not carried out: {card.get('reason') or 'Risk rejected it'}"
    return status


def turn_details(conn: sqlite3.Connection, user_id: str, turn_id: int) -> dict:
    """The audit for one reply, in plain language."""
    row = conn.execute(
        "SELECT * FROM copper_turns WHERE id = ? AND user_id = ? AND status = 'done'",
        (turn_id, user_id),
    ).fetchone()
    if row is None:
        raise CardError("That reply wasn't found.", 404)
    audit = json.loads(row["audit"] or "{}")
    context = audit.get("context", {})
    cards = _cards_for(conn, user_id, [turn_id])[turn_id]
    sections = []

    p = context.get("portfolio", {})
    given = []
    if p:
        held = ", ".join(x["ticker"] for x in p.get("positions", [])) or "none"
        given.append(
            f"Your portfolio when you asked: cash {fmt_money(p['cash'])}, total value "
            f"{fmt_money(p['total_value'])}, positions: {held}."
        )
    if context.get("prices"):
        given.append(
            f"Simulated prices for the {len(context['prices'])} tradeable tickers, and your "
            f"watchlist ({', '.join(context.get('watchlist', [])) or 'empty'})."
        )
    if "open_orders" in context:
        given.append(
            f"Your open orders ({len(context['open_orders'])}) and active alerts "
            f"({len(context.get('alerts', []))})."
        )
    if "market_events" in context:
        events = context["market_events"]
        if events:
            named = "; ".join(f'"{e["headline"]}"' for e in events[:5])
            given.append(f"Today's simulated headlines for your tickers: {named}.")
        else:
            given.append("No simulated market events for your tickers today.")
    on = "on" if audit.get("auto_execute") else "off"
    given.append(
        f"Auto-execute was {on} (caps: {fmt_money(AUTO_MAX_ORDER)} per order, "
        f"{AUTO_MAX_PER_MESSAGE} orders per message)."
    )
    given.append("Every figure came from the Copperline server; Copper is told not to calculate.")
    sections.append({"title": "What Copper was given", "items": given})

    calls = describe_calls(audit, after_fallback=", so nothing was traded by the AI")
    calls += prompt_lines(row)
    sections.append({"title": "The AI call", "items": calls})

    checks = [c["detail"] for c in audit.get("checks", [])]
    if audit.get("withheld"):
        checks.append(f"Figures withheld from the reply: {', '.join(audit['withheld'])}.")
    sections.append({"title": "Checks", "items": checks or ["No checks ran."]})

    card_lines = [f"{_describe_card(c)}: {_card_status(c)}." for c in cards]
    for r in audit.get("refused", []):
        card_lines.append(f"Copper suggested {r['what']}; the server refused it: {r['reason']}")
    sections.append(
        {"title": "Order cards", "items": card_lines or ["Copper didn't propose any changes."]}
    )

    fills = audit.get("fills", [])
    if fills:
        changed = [
            f"Auto-execute {'bought' if f['side'] == 'buy' else 'sold'} "
            f"{fmt_shares(f['quantity'])} {f['ticker']} at {fmt_money(f['price'])}."
            for f in fills
        ]
    else:
        changed = ["Copper changed nothing by itself. Every change waits for your approval."]
    sections.append({"title": "What changed", "items": changed})

    return {
        "turn_id": turn_id,
        "message": row["message"],
        "reply": row["reply"],
        "created_at": row["created_at"],
        "sections": sections,
        "data": context,
    }
