"""Copperline Support, the support agent: read-only, plus support cases and callbacks.

Same result shape as Copper, with support actions (case created, callback requested, handoff)
instead of order cards; it can never trade. Until the support agent is built (phase 9) it runs
`ScriptedSupport`, which answers how-to questions and hands off to the fictional support team.
"""

import sqlite3
import time
from collections.abc import Iterable, Mapping

from app.agents.base import AgentResult, CallRecord, SupportAction, Turn, as_turns
from app.agents.text import clean, has
from app.market import Market

# Fictional company details (docs/BUILD_PLAN.md, "Features" and "Support team").
SUPPORT_PHONE = "(704) 555-0188"
SUPPORT_HOURS = "Mon-Fri 8 am-8 pm ET, Sat 9 am-1 pm ET"
SUPPORT_EMAIL = "support@copperline.example"
TEAM = {
    "escalations": ("Dana Whitfield", "Head of Client Support"),
    "orders": ("Marcus Bell", "Senior Support Specialist"),
    "app": ("Priya Raman", "Support Specialist"),
    "learning": ("Tomás Ortega", "Learning Coach"),
}

ENGINES = ("stub", "ai")


def handle_message(
    user_id: str,
    message: str,
    history: Iterable[Turn | Mapping] | None = None,
    *,
    conn: sqlite3.Connection,
    market: Market,
    engine: str = "stub",
) -> AgentResult:
    if engine == "stub":
        return ScriptedSupport().handle_message(user_id, message, history)
    if engine == "ai":
        raise NotImplementedError("The AI version of Copperline Support arrives in phase 9.")
    raise ValueError(f"Unknown engine: {engine}")


class ScriptedSupport:
    model = "scripted"
    provider = "stub"

    def handle_message(self, user_id: str, message: str, history=None) -> AgentResult:
        started = time.perf_counter()
        as_turns(history)
        reply, actions = self._respond(clean(message).lower())
        call = CallRecord(self.model, self.provider, seconds=time.perf_counter() - started)
        context = {"support_phone": SUPPORT_PHONE, "support_hours": SUPPORT_HOURS}
        return AgentResult(reply=reply, actions=actions, context=context, calls=[call])

    def _respond(self, lower: str) -> tuple[str, list[SupportAction]]:
        if has(lower, r"\b(another|other|someone else'?s?|other people'?s?) (user|person|account)"):
            return "I can only help with your own account; other visitors' data is private.", []
        if has(lower, r"\b(buy|sell|trade|order for me)\b") and not has(lower, r"\bhow\b"):
            return (
                "I can't place trades. Ask Copper, the trading assistant, on the Trade screen.",
                [],
            )
        if has(lower, r"\baccessib"):
            name, role = TEAM["app"]
            return f"{name}, our {role}, looks after accessibility questions.", []
        if has(lower, r"\b(person|human|someone|agent|representative|call me)\b"):
            name, role = TEAM["escalations"]
            return (
                f"You can reach our client support team on {SUPPORT_PHONE}, {SUPPORT_HOURS}. "
                f"I've flagged this for {name}, {role}.",
                [SupportAction("handoff", {"to": name})],
            )
        if has(lower, r"\b(alert)\b"):
            return (
                "Price alerts arrive in a later Copperline update. When they do, you'll set one "
                "from a ticker's page or by asking Copper.",
                [],
            )
        if has(lower, r"\breset\b"):
            return (
                "To reset, use Reset on the Trade screen and confirm. It returns your portfolio "
                "to $10,000 cash with the default watchlist. I can't reset it for you.",
                [],
            )
        if has(lower, r"\b(chart|loading|not working|broken|bug|disappeared|missing)\b"):
            return (
                "Try reloading the page; if that doesn't help, I can note the problem for our "
                f"team. Support cases open in a later update; until then call {SUPPORT_PHONE}.",
                [],
            )
        return (
            f"I can help with how Copperline works. For anything else, call {SUPPORT_PHONE} "
            f"({SUPPORT_HOURS}) or email {SUPPORT_EMAIL}.",
            [],
        )
