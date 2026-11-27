"""Copper, the trading assistant.

`handle_message` returns the reply, order-card proposals, any auto-execute fills and the context
the model was given. Until phase 5 it runs `ScriptedCopper`: free pattern rules over the same
context and card checks the AI will use. The scripted assistant stays as the offline fallback.
"""

import re
import sqlite3
import time
from collections.abc import Iterable, Mapping

from app.agents.base import AgentResult, CallRecord, Proposal, Turn, as_turns
from app.agents.cards import CardRefused, trade_card, watchlist_card
from app.agents.context import copper_context
from app.agents.text import clean, find_tickers, has
from app.market import Market
from app.money import fmt_money, fmt_shares
from app.tickers import unknown_ticker_message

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
        return ScriptedCopper(conn, market).handle_message(user_id, message, history)
    if engine == "ai":
        raise NotImplementedError("The AI version of Copper arrives in phase 5.")
    raise ValueError(f"Unknown engine: {engine}")


def _money(value: float, signed: bool = False) -> str:
    text = fmt_money(abs(value))
    if signed:
        return ("+" if value >= 0 else "-") + text
    return text if value >= 0 else "-" + text


def _pct(value: float, signed: bool = False) -> str:
    return f"{value:+.1f}%" if signed else f"{value:.1f}%"


EXPLANATIONS = {
    "stop": (
        "A stop order waits until the price reaches a level you choose, then becomes a market "
        "order. A sell stop below the current price is often used to limit a loss. Stop orders "
        "arrive in a later Copperline update; for now only market orders are available."
    ),
    "limit": (
        "A limit order only fills at your chosen price or better: a buy limit at or below it, "
        "a sell limit at or above it. Limit orders arrive in a later Copperline update; for now "
        "only market orders are available."
    ),
    "market": (
        "A market order fills straight away at the current simulated price. It's the order type "
        "Copperline supports today, by number of shares or by dollar amount."
    ),
}

SIMULATED_NOTE = "Prices in Copperline are simulated, not real market data."


class ScriptedCopper:
    model = "scripted"
    provider = "stub"

    def __init__(self, conn: sqlite3.Connection, market: Market):
        self.conn = conn
        self.market = market

    def handle_message(self, user_id: str, message: str, history=None) -> AgentResult:
        started = time.perf_counter()
        self.user_id = user_id
        self.context = copper_context(self.conn, self.market, user_id)
        self.positions = {p["ticker"]: p for p in self.context["portfolio"]["positions"]}
        reply, proposals = self._respond(clean(message), as_turns(history))
        call = CallRecord(self.model, self.provider, seconds=time.perf_counter() - started)
        return AgentResult(reply=reply, proposals=proposals, context=self.context, calls=[call])

    # --- routing -----------------------------------------------------------------------------

    def _respond(self, text: str, history: list[Turn]) -> tuple[str, list[Proposal]]:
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
            r"\b(think|should i|how would|what if|thinking about|someday|maybe|would it|"
            r"could i|worth buying)\b",
        ):
            return self._advice(text, lower)
        if has(lower, r"\b(alert|notify)\b"):
            return "Price alerts arrive in a later Copperline update.", []
        if has(lower, r"\bopen orders?\b|\bcancel\b"):
            return "Only market orders are available today, so there are no open orders.", []
        if has(lower, r"\b(stop|limit|trailing)\b") or has(
            lower, r"\bif (it|the price) (drops|falls|rises|goes|hits|reaches)\b"
        ):
            return (
                "Only market orders are available today; limit and stop orders arrive in a later "
                "Copperline update.",
                [],
            )
        if has(lower, r"\b(buy|buying|sell|selling|purchase|get me)\b"):
            reply, cards = self._trades(text)
            return prefix + reply, cards
        return self._figures(text, lower)

    # --- trades --------------------------------------------------------------------------------

    def _trades(self, text: str) -> tuple[str, list[Proposal]]:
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
        line = (
            f"Order card: {card.side} {fmt_shares(card.quantity)} {card.ticker} at about "
            f"{_money(card.estimated_price)} (about {_money(card.estimated_total)})."
        )
        if not card.risk_ok:
            line += f" Risk would reject it: {card.risk_reason}"
        return line

    def _refused(self, exc: CardRefused) -> str:
        return f"I can't set that up: {exc.reason}"

    def _confirm(self, history: list[Turn]) -> tuple[str, list[Proposal]]:
        last = next((t for t in reversed(history) if t.role == "assistant"), None)
        if last and has(last.content, r"\b(buy|buying|sell|selling)\b"):
            return self._trades(last.content.split("?")[0])
        return "What would you like me to set up?", []

    # --- watchlist -----------------------------------------------------------------------------

    def _watchlist(self, text: str, lower: str) -> tuple[str, list[Proposal]]:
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
        tickers = find_tickers(text)
        if tickers:
            price = self.context["prices"][tickers[0]]
            return f"{SIMULATED_NOTE} In the simulator, {tickers[0]} is at {_money(price)}.", []
        return f"{SIMULATED_NOTE} Money in Copperline is virtual too.", []

    def _holding_line(self, ticker: str) -> str:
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

    def _figures(self, text: str, lower: str) -> tuple[str, list[Proposal]]:
        p = self.context["portfolio"]
        tickers = find_tickers(text)
        positions = p["positions"]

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
