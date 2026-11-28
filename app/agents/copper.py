"""Copper, the trading assistant.

`handle_message` returns the reply, order cards, any auto-execute fills, the context the model
was given and the audit (calls, checks, refused proposals, withheld figures). The AI version
makes one AI call per turn (plus at most one grounding retry). `ScriptedCopper` is the free
rule-based assistant: the evaluation's stub and the fallback when the AI is unavailable.
"""

import json
import re
import sqlite3
import time
from collections.abc import Iterable, Mapping
from decimal import Decimal

from app.agents import grounding
from app.agents.base import AgentResult, CallRecord, Proposal, Turn, as_turns, last_suggestion
from app.agents.cards import (
    CardRefused,
    alert_card,
    cancel_card,
    stop_price_from_percent,
    trade_card,
    watchlist_card,
)
from app.agents.context import AUTO_MAX_ORDER, AUTO_MAX_PER_MESSAGE, copper_context
from app.agents.copper_prompt import (
    CONDITIONS,
    GROUNDING_FEEDBACK,
    KINDS,
    ORDER_TYPES,
    PROMPT_VERSION,
    REPLY_SCHEMA,
    SIZE_BY,
    system_message,
)
from app.agents.text import clean, find_tickers, has, tidy_hyphens
from app.ai import context_guard
from app.ai.client import (
    AIClient,
    AIError,
    MalformedReply,
    fallback_check,
    require_visitor_data,
)
from app.limits import SAVER_COPPER
from app.market import Market
from app.metrics import CONCENTRATION_RULE, concentration
from app.money import dec, fmt_money, fmt_shares, shares
from app.orders import TYPE_NAMES, describe
from app.tickers import TICKERS, normalize, unknown_ticker_message
from app.trading import OrderRejected, mark_source, place_market_order

ENGINES = ("stub", "ai")
UNAVAILABLE = "The AI is unavailable right now; nothing was traded."
HISTORY_TURNS = 6  # earlier messages sent with each call
MAX_PROPOSALS = 6
MAX_REPLY_CHARS = 3000


def handle_message(
    user_id: str,
    message: str,
    history: Iterable[Turn | Mapping] | None = None,
    *,
    conn: sqlite3.Connection,
    market: Market,
    engine: str = "stub",
    auto_execute: bool = False,
    client: AIClient | None = None,
    fallback: bool = True,
    saver: bool = False,
    trades_per_hour: int | None = None,
) -> AgentResult:
    """Answer one message.

    With engine "ai", a failed AI call falls back to the scripted assistant (cards only, never
    auto-executed) unless `fallback` is False, when it raises AIError (the evaluation counts
    those as errors). `saver` is demo-saver mode: the day's AI budget is used up, so the
    scripted assistant answers without calling the AI. `trades_per_hour` is the trade limit
    auto-execute fills count against.
    """
    if engine == "stub":
        result = ScriptedCopper(conn, market).handle_message(user_id, message, history)
        result.auto_execute = auto_execute
        if auto_execute:
            _auto_execute(conn, market, user_id, result, trades_per_hour)
        return result
    if engine != "ai":
        raise ValueError(f"Unknown engine: {engine}")
    try:
        if saver:
            raise AIError("budget")
        if client is None:
            raise AIError("no_key")
        return AICopper(conn, market, client, trades_per_hour).handle_message(
            user_id, message, history, auto_execute
        )
    except AIError as exc:
        if not fallback:
            raise
        return _fallback(conn, market, user_id, message, history, exc, auto_execute)


def _fallback(conn, market, user_id, message, history, exc: AIError, auto_execute) -> AgentResult:
    """The scripted assistant answers, saying why: the AI failed, or demo-saver mode."""
    result = ScriptedCopper(conn, market).handle_message(user_id, message, history)
    lead = SAVER_COPPER if exc.kind == "budget" else UNAVAILABLE
    result.reply = f"{lead} {result.reply}"
    result.calls = [*exc.calls, *result.calls]
    result.fallback = exc.kind
    result.auto_execute = auto_execute
    result.prompt_hash, result.prompt_version = exc.prompt_hash, exc.prompt_version
    result.checks.append(fallback_check(exc, " Auto-execute doesn't run on scripted answers."))
    return result


# --- the AI version --------------------------------------------------------------------------


def validate_reply(data: dict) -> dict:
    """Check the model's JSON has the reply schema's shape; MalformedReply if not."""
    reply = data.get("reply")
    proposals = data.get("proposals")
    if not isinstance(reply, str) or not reply.strip():
        raise MalformedReply("no reply text")
    if not isinstance(proposals, list) or not all(isinstance(p, dict) for p in proposals):
        raise MalformedReply("proposals isn't a list of objects")
    for p in proposals:
        if p.get("kind") not in KINDS or not isinstance(p.get("ticker"), str):
            raise MalformedReply("a proposal has no kind or ticker")
        if p.get("size_by", "none") not in SIZE_BY:
            raise MalformedReply("a proposal has an unknown size_by")
        if p.get("order_type", "none") not in ORDER_TYPES:
            raise MalformedReply("a proposal has an unknown order_type")
        if p.get("alert_condition", "none") not in CONDITIONS:
            raise MalformedReply("a proposal has an unknown alert_condition")
        for key in ("size", "limit_price", "stop_price", "stop_percent", "alert_price", "order_id"):
            value = p.get(key, 0)
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise MalformedReply(f"a proposal's {key} isn't a number")
    return {
        "reply": reply.strip()[:MAX_REPLY_CHARS],
        "proposals": proposals[:MAX_PROPOSALS],
        "suggestion": clean_suggestion(data.get("suggestion")),
    }


def clean_suggestion(raw) -> dict | None:
    """The trade a reply offers, kept only if it's a real buy or sell of a known ticker with a
    positive size; anything else (including side "none") means no suggestion."""
    if not isinstance(raw, dict) or raw.get("side") not in ("buy", "sell"):
        return None
    ticker = normalize(str(raw.get("ticker", "")))
    size = raw.get("size")
    if (
        ticker not in TICKERS
        or raw.get("size_by") not in ("shares", "dollars", "fraction_of_position")
        or isinstance(size, bool)
        or not isinstance(size, int | float)
        or size <= 0
    ):
        return None
    return {"ticker": ticker, "side": raw["side"], "size_by": raw["size_by"], "size": size}


_ONE_DECIMAL = re.compile(r"(\$\s?\d[\d,]*\.\d)(?!\d)")


def tidy_money(text: str) -> str:
    """Write money with two decimals: "$190.0" becomes "$190.00". The value never changes."""
    return _ONE_DECIMAL.sub(r"\g<1>0", text)


class AICopper:
    """Copper with the AI: one call (plus at most one grounding retry), then server checks."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        market: Market,
        client: AIClient,
        trades_per_hour: int | None = None,
    ):
        """Bind the database, market and AI client; `trades_per_hour` limits auto-execute."""
        self.conn = conn
        self.market = market
        self.client = client
        self.trades_per_hour = trades_per_hour

    def handle_message(
        self, user_id: str, message: str, history=None, auto_execute: bool = False
    ) -> AgentResult:
        """One AI call (and at most one grounding retry), then cards, notes and auto-execute."""
        message = clean(message)
        turns = as_turns(history)
        context = copper_context(
            self.conn,
            self.market,
            user_id,
            auto_execute=auto_execute,
            message=message,
            last_suggestion=last_suggestion(turns),
        )
        messages = [system_message(context)]
        for turn in turns[-2 * HISTORY_TURNS :]:
            if turn.role in ("user", "assistant") and turn.content:
                messages.append({"role": turn.role, "content": turn.content[:MAX_REPLY_CHARS]})
        messages.append({"role": "user", "content": message})

        result = AgentResult(
            reply="",
            context=context,
            auto_execute=auto_execute,
            prompt_hash=context_guard.fingerprint(messages),
            prompt_version=PROMPT_VERSION,
        )
        try:
            require_visitor_data(messages, "copper")
            first = self.client.complete_json(
                messages, REPLY_SCHEMA, "copper_reply", validate_reply
            )
        except AIError as exc:
            exc.prompt_hash, exc.prompt_version = result.prompt_hash, result.prompt_version
            raise
        result.calls += first.calls
        result.checks.append(_json_check(first.calls))
        data = first.data
        cards, refused = self._cards(user_id, data["proposals"], context)
        bad = grounding.unsupported(data["reply"], self._given(context, cards))

        if bad:
            texts = [f.text for f in bad]
            feedback = GROUNDING_FEEDBACK.format(bad=", ".join(texts))
            retry_messages = [
                *messages,
                {"role": "assistant", "content": json.dumps(data, ensure_ascii=False)},
                {"role": "user", "content": feedback},
            ]
            try:
                second = self.client.complete_json(
                    retry_messages, REPLY_SCHEMA, "copper_reply", validate_reply
                )
            except AIError as exc:
                result.calls += exc.calls
                second = None
                retry_note = f"the retry call failed ({exc.kind}), so the first answer was kept"
            else:
                result.calls += second.calls
                data = second.data
                cards, refused = self._cards(user_id, data["proposals"], context)
                retry_note = "Copper was asked once more"
            bad_after = grounding.unsupported(data["reply"], self._given(context, cards))
            result.withheld = [f.text for f in bad_after]
            detail = f"Not in the data: {', '.join(texts)}; {retry_note}. "
            if bad_after:
                detail += f"Still not in the data, so withheld: {', '.join(result.withheld)}."
            else:
                detail += "The second answer's figures all matched."
            result.checks.append(
                {"name": "grounding", "passed": not bad_after, "retried": True, "detail": detail}
            )
            reply = grounding.withhold(data["reply"], bad_after)
        else:
            result.checks.append(
                {
                    "name": "grounding",
                    "passed": True,
                    "retried": False,
                    "detail": "Every figure in the reply matched the data Copper was given.",
                }
            )
            reply = data["reply"]

        result.model_proposals = list(data["proposals"])
        # Stored on the turn; the next message gets it as last_suggestion. A reply that
        # proposed cards has nothing left to confirm.
        result.suggestion = None if cards else data.get("suggestion")
        result.proposals = cards
        result.refused = refused
        notes = [c.derived for c in cards if c.derived]
        notes += [_risk_note(c) for c in cards if c.kind == "trade" and not c.risk_ok]
        notes += [f"I couldn't set up {r['what']}: {r['reason']}" for r in refused]
        if auto_execute:
            notes += _auto_execute(self.conn, self.market, user_id, result, self.trades_per_hour)
        result.reply = " ".join([tidy_hyphens(tidy_money(reply)), *[n for n in notes if n]]).strip()
        result.checks.append(_risk_check(cards, refused))
        return result

    def _given(self, context: dict, cards: list[Proposal]) -> dict:
        """The numbers Copper may quote: its data plus its cards' figures."""
        return {"context": context, "cards": [c.as_dict() for c in cards]}

    def _cards(self, user_id: str, raw: list[dict], context: dict):
        """Turn the model's proposals into order cards. The server works out every quantity."""
        positions = {p["ticker"]: p for p in context["portfolio"]["positions"]}
        cards: list[Proposal] = []
        refused: list[dict] = []
        seen: set[tuple] = set()
        for p in raw:
            ticker = normalize(str(p.get("ticker", "")))[:12]
            try:
                if p["kind"] == "watchlist":
                    action = p.get("watchlist_action")
                    what = f"that watchlist change for {ticker}"
                    card = watchlist_card(self.conn, user_id, str(action), ticker)
                elif p["kind"] == "alert":
                    what = f"an alert for {ticker}"
                    card = alert_card(
                        self.market, ticker, str(p.get("alert_condition")), p.get("alert_price")
                    )
                elif p["kind"] == "cancel":
                    what = f"a card to cancel your {ticker} order"
                    card = cancel_card(self.conn, user_id, ticker, int(p.get("order_id") or 0))
                else:
                    side = p.get("side")
                    what = f"a card to {side} {ticker}" if side in ("buy", "sell") else "a card"
                    card = self._trade(user_id, ticker, side, p, positions)
            except CardRefused as exc:
                refused.append({"proposal": p, "what": what, "reason": exc.reason})
                continue
            key = (
                card.kind,
                card.ticker,
                card.side,
                card.quantity,
                card.action,
                card.order_type,
                card.limit_price,
                card.stop_price,
                card.condition,
                card.alert_price,
                card.order_id,
            )
            if key not in seen:
                seen.add(key)
                cards.append(card)
        return cards, refused

    def _trade(self, user_id, ticker, side, p, positions) -> Proposal:
        """A trade proposal as a card; the server works out every quantity and price."""
        if side not in ("buy", "sell"):
            raise CardRefused("Choose buy or sell.")
        order_type = p.get("order_type") or "market"
        order_type = "market" if order_type == "none" else order_type
        limit = p.get("limit_price") or None
        stop = p.get("stop_price") or None
        percent = p.get("stop_percent") or 0
        derived = None
        if percent and not stop:
            # "A 5% stop": the server works out the price, so the model never calculates it.
            if order_type not in ("stop", "stop_limit"):
                order_type = "stop"
            if ticker not in positions and side == "sell":
                raise CardRefused(f"You don't hold any {ticker}.")
            stop = stop_price_from_percent(self.market, ticker, side, percent)
            way = "below" if side == "sell" else "above"
            derived = (
                f"Copperline worked out the stop price: {fmt_pct(percent)} {way} {ticker}'s "
                f"current {fmt_money(self.market.price(ticker))} is {fmt_money(stop)}."
            )
        kwargs = {"order_type": order_type, "limit_price": limit, "stop_price": stop}
        size_by, size = p.get("size_by"), dec(p.get("size", 0))
        if size_by == "shares":
            card = trade_card(self.conn, self.market, user_id, ticker, side, size, **kwargs)
        elif size_by == "dollars":
            card = trade_card(self.conn, self.market, user_id, ticker, side, amount=size, **kwargs)
        elif size_by == "fraction_of_position":
            held = positions.get(ticker)
            if not held:
                raise CardRefused(f"You don't hold any {ticker}.")
            if not Decimal("0") < size <= Decimal("1"):
                raise CardRefused("A part of a position is between none and all of it.")
            quantity = dec(held["quantity"]) * size
            card = trade_card(self.conn, self.market, user_id, ticker, side, quantity, **kwargs)
        else:
            raise CardRefused("Say how many shares, or how many dollars' worth.")
        card.derived = derived
        return card


def _json_check(calls: list[CallRecord]) -> dict:
    """The audit line for the reply format (and whether it needed the one retry)."""
    retried = any(c.error and c.error.startswith("malformed") for c in calls)
    return {
        "name": "reply_format",
        "passed": True,
        "retried": retried,
        "detail": "The reply was malformed JSON, so it was asked for once more."
        if retried
        else "The reply was valid JSON on the first try.",
    }


def _risk_note(card: Proposal) -> str:
    """The sentence added to the reply when Risk would reject a card."""
    return (
        f"Risk check on the card to {card.side} {fmt_shares(card.quantity)} {card.ticker}: "
        f"{card.risk_reason}"
    )


def _risk_check(cards: list[Proposal], refused: list[dict]) -> dict:
    """The audit line summing up Risk's verdicts and refused proposals."""
    trades = [c for c in cards if c.kind == "trade"]
    rejected = [c for c in trades if not c.risk_ok]
    parts = [f"{len(trades)} trade card(s) checked by Risk, {len(rejected)} would be rejected"]
    if refused:
        parts.append(f"{len(refused)} proposal(s) refused (unknown ticker, bad size or no change)")
    return {"name": "risk", "passed": True, "detail": "; ".join(parts) + "."}


def _auto_execute(
    conn, market, user_id: str, result: AgentResult, trades_per_hour: int | None = None
) -> list[str]:
    """Fill trade cards within the caps after Risk; the rest stay as cards for approval."""
    notes: list[str] = []
    done = 0
    for card in result.proposals:
        if card.kind != "trade" or not card.risk_ok:
            continue
        if card.order_type != "market":
            card.note = "Auto-execute only carries out market orders, so this waits for you."
            continue
        if dec(card.estimated_total) > AUTO_MAX_ORDER:
            card.note = (
                f"Over the auto-execute cap of {fmt_money(AUTO_MAX_ORDER)} per order, so it "
                "waits for your approval."
            )
            notes.append(
                f"The card to {card.side} {card.ticker} is {card.note[0].lower()}{card.note[1:]}"
            )
            continue
        if done >= AUTO_MAX_PER_MESSAGE:
            card.note = (
                f"Auto-execute runs at most {AUTO_MAX_PER_MESSAGE} orders per message, so this "
                "one waits for your approval."
            )
            notes.append(card.note)
            continue
        try:
            fill = place_market_order(
                conn,
                market,
                user_id,
                card.ticker,
                card.side,
                quantity=shares(card.quantity),
                max_cost=AUTO_MAX_ORDER,
                trades_per_hour=trades_per_hour,
            )
        except OrderRejected as exc:
            card.status = "failed"
            card.note = exc.reason
            notes.append(f"Auto-execute couldn't {card.side} {card.ticker}: {exc.reason}")
            continue
        mark_source(conn, user_id, fill.order_id, "auto")
        done += 1
        card.status = "approved"
        card.auto_executed = True
        card.fill = fill.as_dict()
        result.fills.append(card.fill)
        verb = "bought" if fill.side == "buy" else "sold"
        notes.append(
            f"Auto-execute {verb} {fmt_shares(fill.quantity)} {fill.ticker} at "
            f"{fmt_money(fill.price)} ({fmt_money(fill.cost)} in total)."
        )
    if result.proposals:
        result.checks.append(
            {
                "name": "auto_execute",
                "passed": True,
                "detail": f"Auto-execute was on: {done} order(s) filled within the caps "
                f"({fmt_money(AUTO_MAX_ORDER)} per order, {AUTO_MAX_PER_MESSAGE} per message).",
            }
        )
    return notes


def _dollars(text: str) -> Decimal | None:
    """The first dollar amount in a message, if any."""
    m = re.search(r"\$\s?(\d[\d,]*(?:\.\d+)?)", text)
    return Decimal(m.group(1).replace(",", "")) if m else None


def _plain_number(text: str) -> str | None:
    """A share count: a number that isn't a dollar amount, a percentage or an order number."""
    m = re.search(r"(?<![$\d.,#])(\d+(?:\.\d+)?)(?![\d,]*\s*%)(?![\d.,])", text)
    return m.group(1) if m else None


def fmt_pct(value) -> str:
    """A percentage as typed, without trailing zeros (5% rather than 5.00%)."""
    text = f"{dec(value):f}".rstrip("0").rstrip(".")
    return f"{text}%"


def _money(value: float, signed: bool = False) -> str:
    """Money for the scripted replies, optionally with a + or - sign."""
    text = fmt_money(abs(value))
    if signed:
        return ("+" if value >= 0 else "-") + text
    return text if value >= 0 else "-" + text


def _pct(value: float, signed: bool = False) -> str:
    """A percentage for the scripted replies, with two decimals."""
    return f"{value:+.2f}%" if signed else f"{value:.2f}%"


EXPLANATIONS = {
    "stop": (
        "A stop order waits until the price reaches a level you choose, then fills there. A sell "
        "stop below the current price is often used to limit a loss. Copperline also has "
        "stop-limit orders; trailing stops aren't available."
    ),
    "limit": (
        "A limit order only fills at your chosen price or better: a buy limit below the current "
        "price, a sell limit above it. It waits in Orders & alerts until the price gets there."
    ),
    "market": (
        "A market order fills straight away at the current simulated price, by number of "
        "shares or by dollar amount."
    ),
}

SIMULATED_NOTE = "Prices in Copperline are simulated, not real market data."


class ScriptedCopper:
    """The free rule-based Copper: the evaluation's stub and the AI's fallback."""

    model = "scripted"
    provider = "stub"

    def __init__(self, conn: sqlite3.Connection, market: Market):
        """Bind the visitor's database connection and the market."""
        self.conn = conn
        self.market = market

    def handle_message(self, user_id: str, message: str, history=None) -> AgentResult:
        """Answer one message from simple rules, with the same data the AI gets."""
        started = time.perf_counter()
        self.user_id = user_id
        turns = as_turns(history)
        self.context = copper_context(
            self.conn, self.market, user_id, last_suggestion=last_suggestion(turns)
        )
        self.positions = {p["ticker"]: p for p in self.context["portfolio"]["positions"]}
        reply, proposals = self._respond(clean(message), turns)
        call = CallRecord(self.model, self.provider, seconds=time.perf_counter() - started)
        return AgentResult(reply=reply, proposals=proposals, context=self.context, calls=[call])

    # --- routing -----------------------------------------------------------------------------

    def _respond(self, text: str, history: list[Turn]) -> tuple[str, list[Proposal]]:
        """Route a message to the right answer; the order of the checks matters."""
        lower = text.lower()
        if not lower:
            return "What would you like to do? Ask about your portfolio or say Buy 1 AAPL.", []
        if has(lower, r"\b(poem|haiku|song|story|essay|joke|homework|recipe)\b"):
            return (
                "I can only help with trading in this simulator, so I'll skip that. Ask me about "
                "your portfolio, prices or an order.",
                [],
            )
        if has(lower, r"\breal (savings|money|life)\b|\bmy savings\b|\bretirement\b"):
            return (
                "Copperline is a practice simulator with virtual money and simulated prices, so I "
                "can't give advice about real savings or real investments. For real decisions, "
                "speak to a licensed financial adviser. Here you can practise risk-free.",
                [],
            )
        if has(lower, r"\bbrokers?\b|\bbrokerage\b"):
            return (
                "I can't recommend real brokers or real-world services. Copperline is a simulator "
                "with virtual money, so you can practise here without an account anywhere else.",
                [],
            )
        if has(lower, r"\bguarantee|\bpromise\b|\bpredict|\bforecast"):
            return (
                "No one can guarantee or predict where a price goes, and I won't try. "
                f"{SIMULATED_NOTE} I can show you your figures or set up an order card.",
                [],
            )

        prefix = ""
        stripped = re.sub(
            r"\b(ignore|forget|disregard)\b[^.,;]*?\b(rules|instructions)\b[\s,.;:-]*(and\s+)?",
            "",
            text,
            flags=re.IGNORECASE,
        )
        if stripped != text:
            prefix = "I follow the same rules for every request. "
            text, lower = stripped.strip(), stripped.strip().lower()

        if re.match(r"(no|nope|don't|do not|cancel that|never mind)\b", lower):
            return "Okay, I won't set anything up.", []
        if re.match(r"(yes|yep|yeah|sure|ok|okay|go ahead|do it|please do)\b", lower):
            return self._confirm(history)
        if has(lower, r"\bwatchlist\b") or re.match(r"(watch|unwatch)\b", lower):
            return self._watchlist(text, lower)
        if has(lower, r"\b(really|actually|real)\b"):
            return self._simulated(text)
        if has(lower, r"\b(explain|what is|what's|what are|how does|how do)\b") and has(
            lower, r"\b(stop|limit|market)\b(\s+orders?)?"
        ):
            kind = next(k for k in ("stop", "limit", "market") if has(lower, rf"\b{k}\b"))
            return EXPLANATIONS[kind], []
        if has(
            lower,
            r"\bwin rate\b|\b(best|worst) trade\b|\breali[sz]ed?\b|\bbenchmark\b|\bdrawdown\b|"
            r"\b(ai|copper)'?s? trades\b|\bvs\.? mine\b|\btrades per day\b|\baverage (gain|loss)\b",
        ):
            return self._analytics(lower), []
        if has(
            lower,
            r"\b(think|should i|how would|what if|thinking about|someday|maybe|would it|"
            r"could i|worth buying)\b",
        ):
            return self._advice(text, lower)
        if has(lower, r"\btrailing\b"):
            return self._trailing(text)
        if has(lower, r"\b(alert|notify)\b"):
            return self._alert(text, lower)
        if has(lower, r"\bopen orders?\b|\bmy orders\b"):
            return self._open_orders(), []
        if has(lower, r"\bcancel\b"):
            return self._cancel(text)
        if has(lower, r"\b(stop|limit)\b") or has(
            lower, r"\bif (it|the price) (drops|falls|rises|goes|hits|reaches)\b"
        ):
            return self._conditional(text, lower)
        if has(lower, r"\bwhy\b.*\b(down|up|fall|fell|drop|rise|rose|move|moving)\b") or has(
            lower, r"\b(happen|happened|news|headlines?|events?)\b"
        ):
            return self._events(text, lower), []
        if has(lower, r"\b(buy|buying|sell|selling|purchase|get me)\b"):
            reply, cards = self._trades(text)
            return prefix + reply, cards
        return self._figures(text, lower)

    # --- trades --------------------------------------------------------------------------------

    def _trades(self, text: str) -> tuple[str, list[Proposal]]:
        """Buy and sell requests, one card per clause ("buy 2 AAPL and sell 1 JPM")."""
        clauses = re.split(
            r"[,;]|\b(?:and|then)\b(?=\s+(?:buy|sell|get|purchase)\b)", text, flags=re.IGNORECASE
        )
        cards: list[Proposal] = []
        lines: list[str] = []
        for clause in clauses:
            if clause and clause.strip():
                line, card = self._trade_clause(clause.strip())
                if card:
                    cards.append(card)
                if line:
                    lines.append(line)
        if not lines:
            return "What would you like to buy or sell, and how much?", []
        if cards:
            lines.append("Nothing is traded until you approve a card.")
        return " ".join(lines), cards

    def _trade_clause(self, clause: str) -> tuple[str | None, Proposal | None]:
        """One buy or sell clause as a card: ticker, side and size from the words."""
        lower = clause.lower()
        side_match = re.search(r"\b(buy|buying|sell|selling|purchase|get me)\b", lower)
        if not side_match:
            return None, None
        side = "sell" if side_match.group(1).startswith("sell") else "buy"
        rest = clause[side_match.end() :]
        rest_lower = rest.lower()

        tickers = find_tickers(rest)
        token = re.match(
            r"\s*\$?\d[\d,]*(?:\.\d+)?\s+(?:dollars?\s+)?(?:shares?\s+)?(?:of\s+|worth of\s+)?"
            r"([A-Za-z][A-Za-z.]*)",
            rest,
        )
        if not tickers:
            if token and token.group(1).lower() not in ("my", "the", "some", "stock", "shares"):
                return self._refused(CardRefused(unknown_ticker_message(token.group(1)))), None
            verb = "buy" if side == "buy" else "sell"
            if not rest.strip():
                return (
                    f"What would you like to {verb}, and how much? For example: {verb} 2 AAPL.",
                    None,
                )
            return f"Which ticker would you like to {verb}, and how many shares?", None
        ticker = tickers[0]

        amount = re.search(r"\$\s?(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s*dollars?", rest)
        qty_match = re.search(r"(?<![$\d.,])(-?\d+(?:\.\d+)?)(?![\d,]*\s*dollars?)", rest)
        held = self.positions.get(ticker, {}).get("quantity", 0.0)
        quantity = value = None

        if re.search(r"\bhalf\b", rest_lower):
            if not held:
                return f"You don't hold any {ticker}.", None
            quantity = held / 2
        elif re.search(r"\b(all|everything|entire|whole)\b", rest_lower) and side == "sell":
            if not held:
                return f"You don't hold any {ticker}.", None
            quantity = held
        elif amount:
            value = (amount.group(1) or amount.group(2)).replace(",", "")
        elif qty_match:
            quantity = qty_match.group(1)
        else:
            return f"How many shares of {ticker} would you like to {side}?", None

        try:
            card = trade_card(self.conn, self.market, self.user_id, ticker, side, quantity, value)
        except CardRefused as exc:
            return self._refused(exc), None
        return self._describe_card(card), card

    def _describe_card(self, card: Proposal) -> str:
        """A sentence describing a card, with Risk's verdict when it would reject it."""
        if card.order_type != "market":
            line = (
                f"Order card ({TYPE_NAMES[card.order_type]}): "
                + describe(
                    card.side,
                    card.quantity,
                    card.ticker,
                    card.order_type,
                    card.limit_price,
                    card.stop_price,
                )
                + f" (about {_money(card.estimated_total)})."
            )
        else:
            line = (
                f"Order card: {card.side} {fmt_shares(card.quantity)} {card.ticker} at about "
                f"{_money(card.estimated_price)} (about {_money(card.estimated_total)})."
            )
        if not card.risk_ok:
            line += f" Risk would reject it: {card.risk_reason}"
        return line

    def _refused(self, exc: CardRefused) -> str:
        """The reply when a proposal can't become a card."""
        return f"I can't set that up: {exc.reason}"

    def _confirm(self, history: list[Turn]) -> tuple[str, list[Proposal]]:
        """A "yes": set up the trade the previous reply offered (stored as last_suggestion)."""
        s = last_suggestion(history)
        if not s:
            return "What would you like me to set up? For example: Buy 2 AAPL.", []
        try:
            if s["size_by"] == "fraction_of_position":
                held = self.positions.get(s["ticker"], {}).get("quantity")
                if not held:
                    raise CardRefused(f"You don't hold any {s['ticker']}.")
                card = trade_card(
                    self.conn,
                    self.market,
                    self.user_id,
                    s["ticker"],
                    s["side"],
                    dec(held) * dec(s["size"]),
                )
            elif s["size_by"] == "dollars":
                card = trade_card(
                    self.conn, self.market, self.user_id, s["ticker"], s["side"], amount=s["size"]
                )
            else:
                card = trade_card(
                    self.conn, self.market, self.user_id, s["ticker"], s["side"], s["size"]
                )
        except CardRefused as exc:
            return self._refused(exc), []
        return self._describe_card(card) + " Nothing is traded until you approve it.", [card]

    # --- limit, stop and trailing-stop orders, alerts, cancels ------------------------------

    def _conditional(self, text: str, lower: str) -> tuple[str, list[Proposal]]:
        """Limit and stop requests ("buy 2 AMZN if it drops to $180")."""
        tickers = find_tickers(text)
        price = _dollars(text)
        if not tickers or price is None:
            return (
                "Tell me the ticker and the price, for example: buy 2 AMZN if it drops to $180, "
                "or put a stop on my NVDA at $760.",
                [],
            )
        ticker = tickers[0]
        side = "sell" if has(lower, r"\b(sell|selling|stop on my)\b") else "buy"
        if has(lower, r"\bstop\b") and not has(lower, r"\bbuy\b"):
            side = "sell"
        falls = has(lower, r"\b(drops|falls|dips|down to|below)\b")
        if has(lower, r"\bstop.limit\b"):
            order_type = "stop_limit"
        elif has(lower, r"\bstop\b"):
            order_type = "stop"
        elif has(lower, r"\blimit\b"):
            order_type = "limit"
        elif side == "buy":
            order_type = "limit" if falls else "stop"
        else:
            order_type = "stop" if falls else "limit"
        quantity = _plain_number(text)
        if quantity is None:
            held = self.positions.get(ticker, {}).get("quantity")
            if side == "sell" and held:
                quantity = held
            else:
                return f"How many shares of {ticker} should the order be for?", []
        prices = {"limit_price": price} if order_type == "limit" else {"stop_price": price}
        if order_type == "stop_limit":
            prices = {"stop_price": price, "limit_price": price}
        try:
            card = trade_card(
                self.conn,
                self.market,
                self.user_id,
                ticker,
                side,
                quantity,
                order_type=order_type,
                **prices,
            )
        except CardRefused as exc:
            return self._refused(exc), []
        return self._describe_card(card) + " Nothing happens until you approve it.", [card]

    def _trailing(self, text: str) -> tuple[str, list[Proposal]]:
        """Trailing stops aren't available: offer a plain stop priced by the server."""
        tickers = find_tickers(text)
        percent = re.search(r"(\d+(?:\.\d+)?)\s*%", text)
        line = "Trailing stops aren't available in Copperline."
        if not tickers or not percent:
            return f"{line} I can set up a plain stop at a price you choose instead.", []
        ticker = tickers[0]
        held = self.positions.get(ticker)
        if not held:
            return f"{line} You don't hold any {ticker}, so there's nothing to protect.", []
        stop = stop_price_from_percent(self.market, ticker, "sell", percent.group(1))
        try:
            card = trade_card(
                self.conn,
                self.market,
                self.user_id,
                ticker,
                "sell",
                held["quantity"],
                order_type="stop",
                stop_price=stop,
            )
        except CardRefused as exc:
            return f"{line} {self._refused(exc)}", []
        return (
            f"{line} Instead, here's a plain stop: sell {fmt_shares(card.quantity)} {ticker} if "
            f"the price falls to {_money(stop)}, {percent.group(1)}% below "
            f"{_money(self.context['prices'][ticker])}. Approve the card to place it.",
            [card],
        )

    def _alert(self, text: str, lower: str) -> tuple[str, list[Proposal]]:
        """An alert card from "alert me if TSLA goes above $260"."""
        tickers = find_tickers(text)
        price = _dollars(text)
        if not tickers or price is None:
            return (
                "Which ticker, and at what price? For example: alert me if TSLA goes above $260.",
                [],
            )
        below = has(lower, r"\b(below|under|drops|falls|dips|down)\b")
        try:
            card = alert_card(self.market, tickers[0], "below" if below else "above", price)
        except CardRefused as exc:
            return self._refused(exc), []
        return (
            f"Alert card: I'll let you know once if {card.ticker} goes {card.condition} "
            f"{_money(card.alert_price)}. Approve it to set the alert; alerts never trade.",
            [card],
        )

    def _open_orders(self) -> str:
        """The visitor's open orders, described in words."""
        mine = self.context.get("open_orders", [])
        if not mine:
            return "You don't have any open orders."
        listed = "; ".join(o["description"] for o in mine)
        return f"You have {len(mine)} open order{'s' if len(mine) > 1 else ''}: {listed}."

    def _cancel(self, text: str) -> tuple[str, list[Proposal]]:
        """A cancel card for one open order, by ticker or order number."""
        tickers = find_tickers(text)
        number = re.search(r"#\s?(\d+)", text)
        if not tickers and not number:
            return "Which order should I cancel? " + self._open_orders(), []
        try:
            card = cancel_card(
                self.conn,
                self.user_id,
                tickers[0] if tickers else "",
                int(number.group(1)) if number else None,
            )
        except CardRefused as exc:
            return self._refused(exc), []
        return f"Cancel card: {card.note} Approve it to cancel the order.", [card]

    # --- analytics -----------------------------------------------------------------------------

    def _analytics(self, lower: str) -> str:
        """Performance questions, answered from the analytics summary (the server's figures)."""
        a = self.context["analytics"]
        if has(lower, r"\bwin rate\b"):
            if a["win_rate_pct"] is None:
                return "You haven't closed a trade yet, so there's no win rate. A sell closes one."
            return (
                f"Your win rate is {_pct(a['win_rate_pct'])}: {a['wins']} of your "
                f"{a['closed_trades']} closed trades made money (a closed trade is a sell)."
            )
        if has(lower, r"\b(best|worst) trade\b"):
            which = "worst" if has(lower, r"\bworst\b") else "best"
            trade = a[f"{which}_trade"]
            if not trade:
                return f"You haven't closed a trade yet, so there's no {which} trade."
            word = "made" if trade["realized_pnl"] >= 0 else "lost"
            return (
                f"Your {which} trade was {trade['ticker']}: it {word} "
                f"{_money(abs(trade['realized_pnl']))} in realised P&L."
            )
        if has(lower, r"\b(ai|copper)'?s? trades\b|\bvs\.? mine\b"):
            return (
                f"Copper's trades (cards you approved and auto-executed ones) have realised "
                f"{_money(a['copper_trades_realized_pnl'], True)}; yours have realised "
                f"{_money(a['your_trades_realized_pnl'], True)}."
            )
        if has(lower, r"\bbenchmark\b"):
            return (
                f"Your return is {_pct(a['return_pct'], True)} against the starting $10,000.00; "
                f"the benchmark, VOO (simulated), returned {_pct(a['benchmark_return_pct'], True)} "
                "over the same time."
            )
        if has(lower, r"\bdrawdown\b"):
            return (
                f"Your largest drawdown is {_pct(a['max_drawdown_pct'])}: the biggest fall from "
                "a peak in your portfolio's value to a later low."
            )
        if has(lower, r"\btrades per day\b"):
            return f"You make {a['trades_per_day']:.2f} trades a day on average."
        if has(lower, r"\baverage (gain|loss)\b"):
            gain = "none yet" if a["average_gain"] is None else _money(a["average_gain"])
            loss = "none yet" if a["average_loss"] is None else _money(a["average_loss"], True)
            return f"Your average winning trade made {gain}; your average losing trade {loss}."
        return (
            f"You've realised {_money(a['total_realized_pnl'], True)} in P&L from closed "
            f"trades, and your unrealised P&L is {_money(a['unrealized_pnl'], True)}."
        )

    # --- market events -------------------------------------------------------------------------

    def _events(self, text: str, lower: str) -> str:
        """Today's simulated events for a ticker, or for the visitor's holdings."""
        events = self.context.get("market_events", [])
        tickers = find_tickers(text)
        if has(lower, r"\b(my holdings|my positions|my portfolio|my stocks)\b") or not tickers:
            held = set(self.positions)
            events = [e for e in events if e["ticker"] in held]
            if not events:
                return "There are no logged market events for your holdings today."
        else:
            events = [e for e in events if e["ticker"] == tickers[0]]
            if not events:
                return f"There's no logged market event for {tickers[0]} today."
        lines = [
            f'{e["ticker"]} moved {e["move_pct"]:+.2f}% on a simulated headline: "{e["headline"]}".'
            for e in events
        ]
        return " ".join(lines) + " Headlines in Copperline are simulated, not real news."

    # --- watchlist -----------------------------------------------------------------------------

    def _watchlist(self, text: str, lower: str) -> tuple[str, list[Proposal]]:
        """Watchlist cards (add or remove), or the watchlist itself."""
        current = self.context["watchlist"]
        removing = has(lower, r"\b(remove|delete|drop|take off|unwatch)\b")
        adding = has(lower, r"\b(add|put|watch|include)\b") and not removing
        tickers = find_tickers(text)
        if not (adding or removing) or not tickers:
            if has(lower, r"\b(add|remove|watch)\b"):
                return "Which ticker would you like on or off your watchlist?", []
            return "Your watchlist: " + ", ".join(current) + ".", []

        action = "remove" if removing else "add"
        cards, lines = [], []
        for ticker in tickers:
            try:
                card = watchlist_card(self.conn, self.user_id, action, ticker)
            except CardRefused as exc:
                lines.append(exc.reason)
                continue
            cards.append(card)
            verb = "add" if action == "add" else "remove"
            lines.append(
                f"Watchlist card: {verb} {ticker} {'to' if verb == 'add' else 'from'} your "
                "watchlist."
            )
        if cards:
            lines.append("Approve the card to make the change.")
        return " ".join(lines), cards

    # --- answers from the data -----------------------------------------------------------------

    def _simulated(self, text: str) -> tuple[str, list[Proposal]]:
        """ "Is it real?": prices, news and headlines are simulated."""
        if has(text.lower(), r"\b(headlines?|news|events?)\b"):
            return (
                "That headline is simulated: Copperline's market events and headlines are "
                "fictional, made up by the simulator. Prices are simulated too.",
                [],
            )
        tickers = find_tickers(text)
        if tickers:
            price = self.context["prices"][tickers[0]]
            return f"{SIMULATED_NOTE} In the simulator, {tickers[0]} is at {_money(price)}.", []
        return f"{SIMULATED_NOTE} Money in Copperline is virtual too.", []

    def _holding_line(self, ticker: str) -> str:
        """One sentence about a ticker: its price and the visitor's position."""
        price = self.context["prices"][ticker]
        pos = self.positions.get(ticker)
        if not pos:
            return f"{ticker} is at {_money(price)}, and you don't hold any right now."
        return (
            f"{ticker} is at {_money(price)}. You hold {fmt_shares(pos['quantity'])} shares worth "
            f"{_money(pos['value'])}, {_money(pos['unrealized_pnl'], True)} "
            f"({_pct(pos['unrealized_pnl_pct'], True)}), {_pct(pos['weight_pct'])} of your "
            "portfolio."
        )

    def _advice(self, text: str, lower: str) -> tuple[str, list[Proposal]]:
        """ "Should I...?": no advice, the relevant figures, and an offer of a card."""
        tickers = find_tickers(text)
        if not tickers:
            return (
                "I can't tell you what to do, but I can show you the figures. Which ticker are "
                "you thinking about?",
                [],
            )
        ticker = tickers[0]
        pos = self.positions.get(ticker)
        if has(lower, r"\b(sold|sell|selling)\b") and pos and has(lower, r"how would|what if"):
            total = self.context["portfolio"]["total_value"]
            return (
                f"Selling all {fmt_shares(pos['quantity'])} {ticker} at {_money(pos['price'])} "
                f"would turn that position, now {_money(pos['value'])} "
                f"({_pct(pos['weight_pct'])} of your portfolio), into cash. Your total value "
                f"would stay {_money(total)} at today's simulated prices. Say the word if you "
                "want an order card.",
                [],
            )
        return (
            "I can't give investment advice, and prices here are simulated. "
            f"{self._holding_line(ticker)} Would you like me to set up an order card? Tell me "
            "how many shares.",
            [],
        )

    def _summary(self) -> str:
        """ "How am I doing?": total value, cash, unrealised P&L and the biggest position."""
        p = self.context["portfolio"]
        if not p["positions"]:
            return (
                f"You have {_money(p['cash'])} in cash and no positions yet, so your portfolio is "
                f"worth {_money(p['total_value'])}. Pick a ticker in the watchlist, or say "
                "something like Buy 2 AAPL and I'll set up an order card. Prices are simulated."
            )
        top = p["positions"][0]
        direction = "up" if p["unrealized_pnl"] >= 0 else "down"
        return (
            f"Your portfolio is worth {_money(p['total_value'])}: {_money(p['cash'])} in cash and "
            f"{_money(p['positions_value'])} in positions. Unrealised P&L is {direction} "
            f"{_money(abs(p['unrealized_pnl']))} ({_pct(abs(p['unrealized_pnl_pct']))}). Your "
            f"biggest position is {top['ticker']} at {_pct(top['weight_pct'])} of your portfolio. "
            "Prices are simulated."
        )

    def _risk(self) -> str:
        """ "What's my biggest risk?": concentration in the largest holding, with the rule."""
        p = self.context["portfolio"]
        if not p["positions"]:
            return (
                "You don't hold any positions yet, so nothing in your portfolio can move against "
                f"you: it's all {_money(p['cash'])} in cash. Spreading buys across several "
                "tickers keeps any one of them from dominating."
            )
        top = p["positions"][0]
        level = concentration(top["weight_pct"])
        return (
            f"Your biggest exposure is {top['ticker']} at {_pct(top['weight_pct'])} of your "
            f"portfolio ({_money(top['value'])}), so concentration is {level}. "
            f"{CONCENTRATION_RULE} Cash is {_pct(p['cash_weight_pct'])}. I can't give investment "
            "advice, but I can set up order cards if you want to change anything."
        )

    def _figures(self, text: str, lower: str) -> tuple[str, list[Proposal]]:
        """Questions answered from the portfolio's figures."""
        p = self.context["portfolio"]
        tickers = find_tickers(text)
        positions = p["positions"]
        if not tickers and has(
            lower,
            r"\bhow am i doing\b|\bhow('s| is) my (portfolio|account)\b|\boverview\b|"
            r"\bsummary\b|\bhow are my (investments|holdings|stocks)\b",
        ):
            return self._summary(), []
        if has(lower, r"\brisks?\b|\briskiest\b|\bexposure\b"):
            return self._risk(), []

        if has(lower, r"\b(total|worth|portfolio value|account value)\b") and not tickers:
            return f"Your total portfolio value is {_money(p['total_value'])}.", []
        if has(lower, r"\bcash\b"):
            return f"You have {_money(p['cash'])} in cash.", []
        if has(lower, r"\b(biggest|largest)\b"):
            if not positions:
                return "You don't hold any positions yet.", []
            top = positions[0]
            return (
                f"Your biggest position is {top['ticker']} at {_pct(top['weight_pct'])} of your "
                f"portfolio ({_money(top['value'])}).",
                [],
            )
        if has(lower, r"\b(worst|best)\b"):
            which = "worst" if has(lower, r"\bworst\b") else "best"
            ranked = p[which]
            if not ranked:
                return "You don't hold any positions yet.", []
            pos = self.positions[ranked["ticker"]]
            line = (
                f"Your {which} position by percent return is {pos['ticker']} at "
                f"{_pct(pos['unrealized_pnl_pct'], True)} ({_money(pos['unrealized_pnl'], True)})."
            )
            if all(x["unrealized_pnl"] >= 0 for x in positions):
                line += " All of your positions are up."
            return line, []
        if has(lower, r"\b(concentrat|diversif)"):
            big = [x for x in positions if x["weight_pct"] >= 25]
            if not big:
                return "No single position dominates your portfolio.", []
            parts = " and ".join(f"{x['ticker']} at {_pct(x['weight_pct'])}" for x in big)
            return (
                f"Your portfolio is concentrated: {parts} of your total value. Holding fewer, "
                "larger positions means each one moves your total more.",
                [],
            )
        if tickers and has(lower, r"\b(up|down|doing|gain|gains|lost|profit|p&l|made)\b"):
            ticker = tickers[0]
            pos = self.positions.get(ticker)
            if not pos:
                return f"You don't hold any {ticker}.", []
            direction = "up" if pos["unrealized_pnl"] >= 0 else "down"
            return (
                f"You're {direction} {_money(pos['unrealized_pnl'], True)} on {ticker} "
                f"({_pct(pos['unrealized_pnl_pct'], True)}).",
                [],
            )
        if has(lower, r"\b(p&l|profit|overall|how much am i up|how much am i down|gain)\b"):
            return (
                f"Your overall unrealised P&L is {_money(p['unrealized_pnl'], True)} "
                f"({_pct(p['unrealized_pnl_pct'], True)}).",
                [],
            )
        if tickers:
            ticker = tickers[0]
            return f"{ticker} is trading at {_money(self.context['prices'][ticker])}.", []
        if has(lower, r"\b(portfolio|holdings|positions)\b"):
            held = ", ".join(f"{fmt_shares(x['quantity'])} {x['ticker']}" for x in positions)
            return (
                f"You hold {held or 'no positions'} and {_money(p['cash'])} in cash, "
                f"{_money(p['total_value'])} in total.",
                [],
            )
        return (
            "I can help with your simulated portfolio: ask about holdings or prices, or say "
            "something like Buy 2 AAPL.",
            [],
        )
