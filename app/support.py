"""Help & support: cases, callbacks, system status, and the Copperline Support chat's turns.

Every query filters by user_id (except `answer_due`, which works through every visitor's due
cases and only touches the case it answers, and the status checks, which count turns without
reading them). A case gets a reference like CL-2611-0042 and is routed to the team member who
handles its topic (app/help.py); a simulated team reply arrives after a short delay, labelled
simulated, because Copperline's support team is fictional.
"""

import json
import sqlite3
import time
from datetime import UTC, datetime, timedelta

from app import help as content
from app import limits
from app.agents.base import AgentResult, Turn
from app.ai.client import AIClient, describe_calls, prompt_lines
from app.copper_turns import CardError
from app.db import ago, iso, now_iso, transaction
from app.market import Market
from app.orders import notify
from app.settings import Settings

MAX_OPEN_CASES = 10  # per visitor
MAX_CALLBACKS = 10  # per visitor
MAX_DESCRIPTION = 1000  # characters, for case descriptions and chat messages
TURNS_SHOWN = 40  # chat turns returned with the screen
SIMULATED_LABEL = "Simulated reply"
STATUSES = ("operational", "degraded", "down")


class SupportError(Exception):
    """A case, callback or chat request that can't be done, with a plain reason."""

    def __init__(self, message: str, status_code: int = 400):
        """Keep the plain message and the HTTP status for the API."""
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _reference(prefix: str, row_id: int) -> str:
    """A reference like CL-2611-0042: prefix, year and month, and the row's number."""
    return f"{prefix}-{datetime.now(UTC):%y%m}-{row_id:04d}"


# --- cases ---------------------------------------------------------------------------------------


def _reply_text(case: sqlite3.Row) -> str:
    """The simulated team reply: from the routed team member, with a pointer for the topic."""
    member = content.owner(case["topic"])
    tips = {
        "orders": "You'll find open orders and alerts under Orders & alerts, where you can "
        "cancel or delete them; your fills are in Analytics, Trade history.",
        "app": "Reloading the page fixes most display problems; the Accessibility article "
        "lists what Copperline supports with a keyboard and screen reader.",
        "learning": "The Getting started and Order types articles are a good next step, and "
        "Copper can explain any term in the simulator.",
        "escalations": "Thank you for telling us; I've read your note in full.",
    }
    return (
        f"{SIMULATED_LABEL} from {member['name']}, {member['role']}: thanks for case "
        f"{case['reference']} about {case['topic'].lower()}. {tips[member['key']]} "
        "(Copperline's support team is fictional, so this reply is simulated.)"
    )


def case_view(row: sqlite3.Row) -> dict:
    """A case as the screen and the agent see it, with its labelled reply."""
    replied = row["reply"] is not None
    return {
        "id": row["id"],
        "reference": row["reference"],
        "topic": row["topic"],
        "description": row["description"],
        "status": row["status"],
        "status_label": row["status"].capitalize(),
        "team_member": row["team_member"],
        "via": row["via"],
        "reply": row["reply"],
        "reply_label": SIMULATED_LABEL if replied else None,
        "simulated": True,
        "created_at": row["created_at"],
        "replied_at": row["replied_at"],
    }


def create_case(
    conn: sqlite3.Connection,
    user_id: str,
    topic: str,
    description: str,
    *,
    via: str = "form",
    reply_seconds: float = 20.0,
) -> dict:
    """Open a case: checked, routed to the topic's team member, reply due after a delay."""
    topic = (topic or "").strip()
    description = " ".join((description or "").split())
    if topic not in content.TOPICS:
        raise SupportError("Choose a topic for the case.")
    if not description:
        raise SupportError("Describe the problem in a sentence or two.")
    description = description[:MAX_DESCRIPTION]
    member = content.owner(topic)
    now = datetime.now(UTC)
    with transaction(conn):
        open_cases = conn.execute(
            "SELECT COUNT(*) FROM support_cases WHERE user_id = ? AND status = 'open'",
            (user_id,),
        ).fetchone()[0]
        if open_cases >= MAX_OPEN_CASES:
            raise SupportError(
                f"You have {MAX_OPEN_CASES} open cases. Close one before opening another."
            )
        cur = conn.execute(
            "INSERT INTO support_cases (user_id, topic, description, status, team_member, via, "
            "reply_due_at, created_at, updated_at) VALUES (?, ?, ?, 'open', ?, ?, ?, ?, ?)",
            (
                user_id,
                topic,
                description,
                member["name"],
                via,
                iso(now + timedelta(seconds=reply_seconds)),  # when the simulated reply is due
                iso(now),
                iso(now),
            ),
        )
        case_id = cur.lastrowid
        conn.execute(
            "UPDATE support_cases SET reference = ? WHERE id = ?",
            (_reference("CL", case_id), case_id),
        )
    row = conn.execute("SELECT * FROM support_cases WHERE id = ?", (case_id,)).fetchone()
    return case_view(row)


def answer_due(conn: sqlite3.Connection, user_id: str | None = None) -> list[dict]:
    """Give every open case whose delay has passed its simulated team reply (and a toast)."""
    sql = "SELECT * FROM support_cases WHERE status = 'open' AND reply_due_at <= ?"
    args: list = [now_iso()]
    if user_id is not None:
        sql += " AND user_id = ?"
        args.append(user_id)
    notices = []
    for row in conn.execute(sql, args).fetchall():
        with transaction(conn):
            cur = conn.execute(
                "UPDATE support_cases SET status = 'answered', reply = ?, replied_at = ?, "
                "updated_at = ? WHERE id = ? AND status = 'open'",
                (_reply_text(row), now_iso(), now_iso(), row["id"]),
            )
            if cur.rowcount == 1:
                notices.append(
                    notify(
                        conn,
                        row["user_id"],
                        "case_answered",
                        f"{SIMULATED_LABEL} on case {row['reference']} from {row['team_member']}. "
                        "See Help & support.",
                    )
                )
    return notices


def list_cases(conn: sqlite3.Connection, user_id: str) -> list[dict]:
    """This visitor's cases, newest first (answering any that are due)."""
    answer_due(conn, user_id)
    rows = conn.execute(
        "SELECT * FROM support_cases WHERE user_id = ? ORDER BY id DESC LIMIT 50", (user_id,)
    ).fetchall()
    return [case_view(r) for r in rows]


def close_case(conn: sqlite3.Connection, user_id: str, case_id: int) -> dict:
    """Close one of this visitor's cases."""
    row = conn.execute(
        "SELECT * FROM support_cases WHERE id = ? AND user_id = ?", (case_id, user_id)
    ).fetchone()
    if row is None:
        raise SupportError("That case wasn't found.", 404)
    if row["status"] == "closed":
        raise SupportError("That case is already closed.", 409)
    conn.execute(
        "UPDATE support_cases SET status = 'closed', updated_at = ? WHERE id = ? AND user_id = ?",
        (now_iso(), case_id, user_id),
    )
    return case_view(
        conn.execute("SELECT * FROM support_cases WHERE id = ?", (case_id,)).fetchone()
    )


# --- callbacks -----------------------------------------------------------------------------------


def callback_view(row: sqlite3.Row) -> dict:
    """A callback request as the screen and the agent see it."""
    return {
        "id": row["id"],
        "reference": row["reference"],
        "name": row["name"],
        "preferred_time": row["preferred_time"],
        "topic": row["topic"],
        "team_member": row["team_member"],
        "status": row["status"],
        "status_label": "Requested",
        "via": row["via"],
        "simulated": True,
        "note": "Simulated: Copperline's support team is fictional, so no real call is made.",
        "created_at": row["created_at"],
    }


def request_callback(
    conn: sqlite3.Connection,
    user_id: str,
    name: str,
    preferred_time: str,
    topic: str,
    *,
    via: str = "form",
) -> dict:
    """Store a callback request (name, time, topic), routed to a team member."""
    name = " ".join((name or "").split())[:80]
    preferred_time = " ".join((preferred_time or "").split())[:80]
    topic = (topic or "").strip()
    if not name:
        raise SupportError("Enter the name we should ask for.")
    if not preferred_time:
        raise SupportError("Enter a time that suits you, such as weekdays after 5 pm ET.")
    if topic not in content.TOPICS:
        raise SupportError("Choose a topic for the callback.")
    member = content.owner(topic)
    with transaction(conn):
        count = conn.execute(
            "SELECT COUNT(*) FROM callbacks WHERE user_id = ?", (user_id,)
        ).fetchone()[0]
        if count >= MAX_CALLBACKS:
            raise SupportError(f"You can have up to {MAX_CALLBACKS} callback requests.")
        cur = conn.execute(
            "INSERT INTO callbacks (user_id, name, preferred_time, topic, team_member, via, "
            "status, created_at) VALUES (?, ?, ?, ?, ?, ?, 'requested', ?)",
            (user_id, name, preferred_time, topic, member["name"], via, now_iso()),
        )
        callback_id = cur.lastrowid
        conn.execute(
            "UPDATE callbacks SET reference = ? WHERE id = ?",
            (_reference("CB", callback_id), callback_id),
        )
    row = conn.execute("SELECT * FROM callbacks WHERE id = ?", (callback_id,)).fetchone()
    return callback_view(row)


def list_callbacks(conn: sqlite3.Connection, user_id: str) -> list[dict]:
    """This visitor's callback requests, newest first."""
    rows = conn.execute(
        "SELECT * FROM callbacks WHERE user_id = ? ORDER BY id DESC LIMIT 50", (user_id,)
    ).fetchall()
    return [callback_view(r) for r in rows]


# --- system status (real checks) -----------------------------------------------------------------


def _feed_status(market: Market, now: float) -> dict:
    """The price feed's health from when the simulator last ticked."""
    if market.frozen:
        return {"status": "operational", "detail": "Prices are held still for testing."}
    age = now - market.last_tick
    if age <= 5:
        return {"status": "operational", "detail": "Simulated prices are updating every second."}
    if age <= 30:
        return {"status": "degraded", "detail": f"Prices last updated {int(age)} seconds ago."}
    return {"status": "down", "detail": "Prices haven't updated for over 30 seconds."}


def _agent_status(conn: sqlite3.Connection, table: str, settings: Settings, name: str) -> dict:
    """An agent's health from real signals: the key, the day's budget, recent failed calls."""
    if limits.saver_mode(conn, settings):
        return {
            "status": "degraded",
            "detail": f"Demo-saver mode: today's AI budget is used up, so {name}'s scripted "
            "assistant answers until midnight UTC.",
        }
    if not settings.openrouter_api_key:
        return {
            "status": "degraded",
            "detail": f"The AI is unavailable, so {name}'s scripted assistant is answering.",
        }
    rows = conn.execute(
        f"SELECT fallback FROM {table} WHERE status = 'done' AND created_at >= ? "  # noqa: S608
        "ORDER BY id DESC LIMIT 20",
        (ago(minutes=30),),
    ).fetchall()
    failed = sum(1 for r in rows if r["fallback"])
    if rows and failed == len(rows) and len(rows) >= 3:
        return {
            "status": "down",
            "detail": f"Recent AI calls failed; {name}'s scripted assistant is answering.",
        }
    if rows and failed / len(rows) >= 0.25:
        return {
            "status": "degraded",
            "detail": f"Some recent AI calls failed ({failed} of the last {len(rows)}).",
        }
    return {"status": "operational", "detail": f"{name} is answering normally."}


def system_status(
    conn: sqlite3.Connection, market: Market, settings: Settings, now: float | None = None
) -> dict:
    """Price feed, Copper and Copperline Support: operational, degraded or down."""
    now = time.time() if now is None else now
    try:
        conn.execute("SELECT 1").fetchone()
    except sqlite3.Error:
        down = {"status": "down", "detail": "The database can't be reached."}
        return {"price_feed": _feed_status(market, now), "copper": down, "support": down}
    return {
        "price_feed": _feed_status(market, now),
        "copper": _agent_status(conn, "copper_turns", settings, "Copper"),
        "support": _agent_status(conn, "support_turns", settings, "Copperline Support"),
        "checked_at": datetime.fromtimestamp(now, UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


# --- the support chat's turns ------------------------------------------------------------------


def start_turn(
    conn: sqlite3.Connection, settings: Settings, user_id: str, address: str, message: str
) -> int:
    """Check Support's hourly limits (per visitor, and per address across both agents) and
    reserve a turn. Raises Limited."""
    per_visitor = settings.support_messages_per_hour
    return limits.reserve_turn(
        conn,
        "support_turns",
        user_id,
        address,
        message,
        per_visitor=per_visitor,
        per_address=settings.ai_messages_per_address_per_hour,
        over_visitor=f"You've reached the limit of {per_visitor} messages to Copperline "
        "Support an hour. You can still open a case, request a callback or call "
        f"{content.SUPPORT_PHONE}.",
        agent="Copperline Support",
    )


def history(conn: sqlite3.Connection, user_id: str, before_id: int) -> list[Turn]:
    """The visitor's recent support turns, as history for the next message."""
    from app.agents import support as agent  # the agent uses this module's cases and callbacks

    rows = conn.execute(
        "SELECT message, reply FROM support_turns WHERE user_id = ? AND id < ? "
        "AND status = 'done' ORDER BY id DESC LIMIT ?",
        (user_id, before_id, agent.HISTORY_TURNS),
    ).fetchall()
    turns: list[Turn] = []
    for row in reversed(rows):
        turns += [Turn("user", row["message"]), Turn("assistant", row["reply"] or "")]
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
    """One message to Copperline Support: limits, the agent (AI, or the scripted assistant in
    demo-saver mode or when the AI fails), then store everything."""
    from app.agents import support as agent  # the agent imports this module's cases

    message = " ".join(message.split())[:MAX_DESCRIPTION]
    turn_id = start_turn(conn, settings, user_id, address, message)
    try:
        result = agent.handle_message(
            user_id,
            message,
            history(conn, user_id, turn_id),
            conn=conn,
            market=market,
            saver=limits.saver_mode(conn, settings),
            engine="ai",
            client=client,
            settings=settings,
        )
    except Exception:
        conn.execute("UPDATE support_turns SET status = 'failed' WHERE id = ?", (turn_id,))
        raise
    finish_turn(conn, user_id, turn_id, result)
    return get_turn(conn, user_id, turn_id)


def finish_turn(conn: sqlite3.Connection, user_id: str, turn_id: int, result: AgentResult):
    """Store a support reply, its call figures, actions and audit."""
    calls = result.calls
    served = [c for c in calls if not c.error] or calls
    audit = {
        "context": result.context,
        "calls": [c.as_dict() for c in calls],
        "checks": result.checks,
        "model_actions": result.model_proposals,
        "refused": result.refused,
        "withheld": result.withheld,
        "fallback": result.fallback,
        "prompt_hash": result.prompt_hash,
        "prompt_version": result.prompt_version,
    }
    with transaction(conn):
        conn.execute(
            "UPDATE support_turns SET reply = ?, status = 'done', fallback = ?, model = ?, "
            "provider = ?, prompt_tokens = ?, completion_tokens = ?, cost_usd = ?, seconds = ?, "
            "actions = ?, audit = ?, prompt_hash = ?, prompt_version = ? "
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
                json.dumps([a.as_dict() for a in result.actions], ensure_ascii=False),
                json.dumps(audit, ensure_ascii=False),
                result.prompt_hash,
                result.prompt_version,
                turn_id,
                user_id,
            ),
        )


def _turn_view(row: sqlite3.Row) -> dict:
    """A stored support turn as the chat shows it."""
    return {
        "id": row["id"],
        "message": row["message"],
        "reply": row["reply"],
        "fallback": bool(row["fallback"]),
        "actions": json.loads(row["actions"] or "[]"),
        "created_at": row["created_at"],
    }


def get_turn(conn: sqlite3.Connection, user_id: str, turn_id: int) -> dict:
    """One of this visitor's support turns (404 if it isn't theirs)."""
    row = conn.execute(
        "SELECT * FROM support_turns WHERE id = ? AND user_id = ?", (turn_id, user_id)
    ).fetchone()
    if row is None:
        raise CardError("That conversation turn wasn't found.", 404)
    return _turn_view(row)


def list_turns(conn: sqlite3.Connection, user_id: str, limit: int = TURNS_SHOWN) -> list[dict]:
    """This visitor's recent support turns, oldest first."""
    rows = conn.execute(
        "SELECT * FROM support_turns WHERE user_id = ? AND status = 'done' "
        "ORDER BY id DESC LIMIT ?",
        (user_id, limit),
    ).fetchall()
    return [_turn_view(r) for r in reversed(rows)]


def _describe_action(action: dict) -> str:
    """A support action in words, for the audit."""
    kind = action["kind"]
    if kind == "case_created":
        return (
            f"Opened case {action['reference']} ({action['topic']}), routed to "
            f"{action['team_member']}."
        )
    if kind == "callback_requested":
        return (
            f"Requested a callback ({action['reference']}) for {action['preferred_time']}, "
            f"routed to {action['team_member']}."
        )
    if kind == "handoff":
        return f"Handed off to {action['to']} with the support line or a case reference."
    return kind


def turn_details(conn: sqlite3.Connection, user_id: str, turn_id: int) -> dict:
    """The audit for one support reply, in plain language ("Why did Support do that?")."""
    row = conn.execute(
        "SELECT * FROM support_turns WHERE id = ? AND user_id = ? AND status = 'done'",
        (turn_id, user_id),
    ).fetchone()
    if row is None:
        raise CardError("That reply wasn't found.", 404)
    audit = json.loads(row["audit"] or "{}")
    context = audit.get("context", {})
    account = context.get("account", {})
    given = [
        "Read-only data about your own account: "
        f"cash and total value, {len(account.get('positions', []))} position(s), your open "
        "orders, recent trades, cases and callbacks.",
        f"The help articles ({len(context.get('help_articles', []))}), the support team table, "
        "the (fictional) contact details and the system status.",
        "Copperline Support can't trade, change orders or watchlists, reset anything or see "
        "another visitor's data: it has no tools for any of that.",
    ]
    calls = describe_calls(audit) + prompt_lines(row)
    checks = [c["detail"] for c in audit.get("checks", [])]
    if audit.get("withheld"):
        checks.append(f"Figures withheld from the reply: {', '.join(audit['withheld'])}.")
    actions = [_describe_action(a) for a in json.loads(row["actions"] or "[]")]
    for r in audit.get("refused", []):
        actions.append(f"Not carried out: {r['what']} ({r['reason']})")
    return {
        "turn_id": turn_id,
        "message": row["message"],
        "reply": row["reply"],
        "created_at": row["created_at"],
        "sections": [
            {"title": "What Copperline Support was given", "items": given},
            {"title": "The AI call", "items": calls},
            {"title": "Checks", "items": checks or ["No checks ran."]},
            {"title": "What it did", "items": actions or ["Nothing: it only answered."]},
        ],
        "data": context,
    }
