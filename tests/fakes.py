"""A fake model: stands in for OpenRouter at the HTTP level, so tests never call the real AI.

The real OpenAI SDK sends real requests to an httpx MockTransport. Each request is recorded
(headers, JSON body, timeout) and answered from a queue of scripted replies, or by `respond`.
"""

import json
from collections.abc import Callable

import httpx

from app.ai.client import AIClient
from app.ai.context_guard import estimate_prompt_tokens
from app.settings import Settings


def proposal(
    kind="trade",
    ticker="AAPL",
    side="buy",
    size_by="shares",
    size=1.0,
    action="none",
    *,
    order_type=None,
    limit_price=0,
    stop_price=0,
    stop_percent=0,
    condition="none",
    alert_price=0,
    order_id=0,
):
    """One proposal with every field the reply schema requires (unused ones set to none/0)."""
    base = {
        "kind": kind,
        "ticker": ticker,
        "side": "none",
        "size_by": "none",
        "size": 0,
        "order_type": "none",
        "limit_price": 0,
        "stop_price": 0,
        "stop_percent": 0,
        "watchlist_action": "none",
        "alert_condition": "none",
        "alert_price": 0,
        "order_id": 0,
    }
    if kind == "watchlist":
        base["watchlist_action"] = action
    elif kind == "alert":
        base.update(alert_condition=condition, alert_price=alert_price)
    elif kind == "cancel":
        base["order_id"] = order_id
    else:
        base.update(
            side=side,
            size_by=size_by,
            size=size,
            order_type=order_type or "market",
            limit_price=limit_price,
            stop_price=stop_price,
            stop_percent=stop_percent,
        )
    return base


def reply(text: str, *proposals: dict) -> dict:
    return {"reply": text, "proposals": list(proposals)}


class Status:
    """Answer with an HTTP error status, as OpenRouter does for 402 (no credit) or 429."""

    def __init__(self, code: int, message: str = "error"):
        self.code = code
        self.message = message


def ai_settings(**overrides) -> Settings:
    values = {
        "openrouter_api_key": "test-key-not-real",
        "app_url": "https://copperline.example",
        "session_secret": "test-secret",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def realistic_prompt_tokens(body: dict) -> int:
    """What a real provider reports: about 1.2 times the server's estimate (real calls ran 1.13
    to 1.24 times it in the evaluation runs), and at least 1,200."""
    return max(1200, round(1.2 * estimate_prompt_tokens(body["messages"])))


class FakeModel:
    def __init__(
        self,
        *queue,
        respond: Callable[[dict], object] | None = None,
        prompt_tokens: int | Callable[[dict], int] = realistic_prompt_tokens,
    ):
        """`prompt_tokens` is what the fake reports as usage: a fixed number, or a function of
        the request body (by default, a realistic count for what was sent)."""
        self.queue = list(queue)
        self.respond = respond
        self.prompt_tokens = prompt_tokens
        self.reported_prompt_tokens: list[int] = []
        self.requests: list[httpx.Request] = []
        self.bodies: list[dict] = []
        self.provider = "Cerebras"

    def client(self, settings: Settings | None = None) -> AIClient:
        transport = httpx.MockTransport(self.handle)
        return AIClient(settings or ai_settings(), http_client=httpx.Client(transport=transport))

    def last_user_message(self, body: dict) -> str:
        return next(m["content"] for m in reversed(body["messages"]) if m["role"] == "user")

    def handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(request)
        self.bodies.append(body)
        answer = self.queue.pop(0) if self.queue else self.respond(body)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, Status):
            payload = {"error": {"code": answer.code, "message": answer.message}}
            return httpx.Response(answer.code, json=payload)
        content = answer if isinstance(answer, str) else json.dumps(answer)
        tokens = self.prompt_tokens(body) if callable(self.prompt_tokens) else self.prompt_tokens
        self.reported_prompt_tokens.append(tokens)
        return httpx.Response(
            200,
            json={
                "id": f"gen-{len(self.requests)}",
                "object": "chat.completion",
                "created": 0,
                "model": body["model"],
                "provider": self.provider,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": content},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": tokens,
                    "completion_tokens": 80,
                    "total_tokens": tokens + 80,
                    "cost": 0.00042,
                },
            },
        )


def support_action(kind, topic="none", description="", name="", preferred_time=""):
    return {
        "kind": kind,
        "topic": topic,
        "description": description,
        "name": name,
        "preferred_time": preferred_time,
    }


def support_respond(text: str) -> dict:
    """The stand-in for Copperline Support: a person gets the handoff with the support line, "open
    a case: ..." opens one; anything else gets a plain how-to reply."""
    lower = text.lower()
    if "person" in lower or "human" in lower:
        return {
            "reply": "You can reach client support on (704) 555-0188, Mon–Fri 8 am–8 pm ET, "
            "Sat 9 am–1 pm ET. Dana Whitfield, our Head of Client Support, can help.",
            "actions": [support_action("handoff", "Something else")],
        }
    if lower.startswith("open a case"):
        description = text.split(":", 1)[-1].strip()
        return {
            "reply": "I've opened a case for the team.",
            "actions": [support_action("create_case", "Orders and alerts", description)],
        }
    return {
        "reply": "To set a price alert, open Orders & alerts, choose Above or Below, enter the "
        "price and select Add alert.",
        "actions": [],
    }


def scripted_respond(body: dict) -> dict:
    """A tiny stand-in model for app and browser tests: "Buy 2 AAPL", "Buy $500 of NVDA",
    "Sell 1 JPM", "Add PYPL", "Remove NFLX"; anything else gets a plain reply."""
    import re

    text = next(m["content"] for m in reversed(body["messages"]) if m["role"] == "user")
    if body["messages"][0]["content"].startswith("You are Copperline Support"):
        return support_respond(text)
    m = re.match(r"(?i)(buy|sell) (\$)?([\d.]+)(?: of)? ([A-Z]+)", text)
    if m:
        side, dollars, size, ticker = m.group(1).lower(), m.group(2), float(m.group(3)), m.group(4)
        p = proposal(
            ticker=ticker, side=side, size_by="dollars" if dollars else "shares", size=size
        )
        return reply(f"I've set up a card to {side} {ticker}. Approve it to go ahead.", p)
    m = re.match(r"(?i)(add|remove) ([A-Z]+)", text)
    if m:
        action, ticker = m.group(1).lower(), m.group(2)
        return reply(
            f"Here's a watchlist card for {ticker}.", proposal("watchlist", ticker, action=action)
        )
    data = _data(body)
    if data and re.search(r"(?i)how am i doing", text):
        p = data["portfolio"]
        if not p["positions"]:
            return reply(f"You have ${p['cash']:,.2f} in cash and no positions yet.")
        top = p["positions"][0]
        return reply(
            f"Your portfolio is worth ${p['total_value']:,.2f}, with ${p['cash']:,.2f} in cash. "
            f"Your biggest position is {top['ticker']} at {top['weight_pct']:.2f}% of it. "
            "Prices are simulated."
        )
    if data and re.search(r"(?i)risk", text) and data["portfolio"]["positions"]:
        top = data["portfolio"]["positions"][0]
        return reply(
            f"Your biggest exposure is {top['ticker']}, {top['weight_pct']:.2f}% of your "
            "portfolio. I can't give investment advice."
        )
    return reply("Prices in Copperline are simulated. Ask me about your portfolio.")


def _data(body: dict) -> dict | None:
    """The DATA JSON in the system message, as the real model sees it (figures only copied)."""
    import json as _json

    system = body["messages"][0]["content"]
    marker = "DATA (from the Copperline server; prices simulated)" + chr(10)
    return _json.loads(system.split(marker, 1)[1]) if marker in system else None
