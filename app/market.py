"""Simulated market: random price moves per ticker, a day of 1-minute history and market events.

Prices are simulated. On startup each ticker gets 24 hours of 1-minute history ending at its
starting price, so charts are never empty. `freeze` pins prices for tests and the evaluation.

Market events are fictional: every few minutes one ticker jumps or drops 2-6% with a headline
built from templates (no real people, quotes or news), always labelled "Simulated headline".
`apply_event` injects one on purpose, for tests and the evaluation fixture, even while frozen.
"""

import asyncio
import json
import logging
import math
import random
import threading
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from app.money import cents
from app.tickers import TICKERS, normalize

HISTORY_MINUTES = 24 * 60
TICK_SECONDS = 1.0
# Volatility is annualised, and one simulated trading day lasts a full 24 hours (the day of
# history and the live ticks both count as one day), so 252 days of 24 hours make a year. A
# volatility of 0.35 then gives daily moves with a standard deviation of about 2.2%.
SECONDS_PER_TRADING_YEAR = 252 * 24 * 3600
MIN_PRICE = 0.01

logger = logging.getLogger("copperline.events")

EVENT_LABEL = "Simulated headline"
EVENT_MOVE_PCT = (2.0, 6.0)  # the size of a random event's move, either way
EVENTS_KEPT = 500
# Headline templates describe only the simulated market move: a ticker, the size of the move
# and simulated trading. No invented company events (products, earnings, lawsuits, executives,
# deals), no people and no quotes. {t} is the ticker, {p} the size of the move.
HEADLINES_UP = (
    "Simulated buying lifts {t} {p}%",
    "{t} rises {p}% in simulated trading on heavy buying",
    "{t} climbs {p}% as simulated buyers step in",
    "{t} jumps {p}% in a burst of simulated trading",
)
HEADLINES_DOWN = (
    "{t} falls {p}% in simulated trading on heavy selling",
    "Simulated selling pulls {t} down {p}%",
    "{t} slips {p}% as simulated sellers step in",
    "{t} drops {p}% in a burst of simulated trading",
)


def headline_for(template: str, ticker: str, move: float) -> str:
    """Fill a template: "{t} falls {p}% ..." with NVDA and -4.0 gives "NVDA falls 4% ..."."""
    return template.format(t=ticker, p=f"{abs(move):g}")


@dataclass(frozen=True)
class MarketEvent:
    """A simulated market event: a fictional headline and the move it caused."""

    id: int
    time: int  # unix seconds
    ticker: str
    move_pct: float  # signed, one decimal: -4.0 means the price dropped 4.0%
    headline: str
    price_before: float
    price_after: float

    def as_dict(self) -> dict:
        """The event as JSON, labelled "Simulated headline"."""
        return {
            "id": self.id,
            "time": self.time,
            "ticker": self.ticker,
            "name": TICKERS[self.ticker].name,
            "move_pct": self.move_pct,
            "direction": "up" if self.move_pct > 0 else "down",
            "headline": self.headline,
            "price_before": self.price_before,
            "price_after": self.price_after,
            "label": EVENT_LABEL,
            "simulated": True,
        }


def _sigma(volatility: float, seconds: float) -> float:
    """The standard deviation of a price move over `seconds`, from annual volatility."""
    return volatility * math.sqrt(seconds / SECONDS_PER_TRADING_YEAR)


class Market:
    """The shared simulated market: prices, a day of history and market events."""

    def __init__(self, seed: int | None = None, now: float | None = None):
        """Start every ticker at its starting price with a day of backfilled history."""
        self._rng = random.Random(seed)
        self._lock = threading.Lock()
        self._frozen = False
        now = time.time() if now is None else now
        self._prices: dict[str, float] = {}
        self._history: dict[str, deque[tuple[int, float]]] = {}
        self._events: deque[MarketEvent] = deque(maxlen=EVENTS_KEPT)
        self._event_seq = 0
        self._last_tick = now  # when the simulator last ran (the price feed's health check)
        for t in TICKERS.values():
            self._prices[t.symbol] = t.start_price
            self._history[t.symbol] = self._backfill(t.start_price, t.volatility, now)

    def _backfill(self, price: float, volatility: float, now: float) -> deque:
        """Walk backwards from the current price to build a day of 1-minute closes."""
        sigma = _sigma(volatility, 60)
        minute = int(now // 60) * 60
        points = [(minute, round(price, 2))]
        for i in range(1, HISTORY_MINUTES):
            price = max(MIN_PRICE, price / math.exp(self._rng.gauss(0, sigma)))
            points.append((minute - 60 * i, round(price, 2)))
        points.reverse()
        return deque(points, maxlen=HISTORY_MINUTES)

    @property
    def frozen(self) -> bool:
        """True while prices are held still (tests and the evaluation)."""
        return self._frozen

    @property
    def last_tick(self) -> float:
        """When the simulator last ran (unix seconds), frozen or not."""
        return self._last_tick

    def tick(self, seconds: float = TICK_SECONDS, now: float | None = None) -> None:
        """Move every price by one random step; does nothing while frozen."""
        now = time.time() if now is None else now
        with self._lock:
            self._last_tick = now
            if self._frozen:
                return
            for symbol, ticker in TICKERS.items():
                sigma = _sigma(ticker.volatility, seconds)
                step = math.exp(self._rng.gauss(-0.5 * sigma * sigma, sigma))
                self._prices[symbol] = max(MIN_PRICE, self._prices[symbol] * step)
                self._record(symbol, now)

    def _record(self, symbol: str, now: float) -> None:
        """Write a ticker's current price into its 1-minute history."""
        minute = int(now // 60) * 60
        history = self._history[symbol]
        point = (minute, round(self._prices[symbol], 2))
        if history and history[-1][0] == minute:
            history[-1] = point
        else:
            history.append(point)

    def freeze(self, prices: Mapping[str, float] | None = None, now: float | None = None) -> None:
        """Stop all price moves, optionally setting some tickers to given values first."""
        prices = dict(prices or {})
        for symbol, value in prices.items():
            if normalize(symbol) not in TICKERS:
                raise ValueError(f"Unknown ticker: {symbol}")
            if not float(value) > 0:
                raise ValueError(f"Price must be above zero: {symbol}")
        now = time.time() if now is None else now
        with self._lock:
            self._frozen = True
            for symbol, value in prices.items():
                symbol = normalize(symbol)
                self._prices[symbol] = float(value)
                self._record(symbol, now)

    def apply_event(
        self,
        ticker: str,
        move_pct: float,
        headline: str | None = None,
        now: float | None = None,
    ) -> MarketEvent:
        """Move one ticker by `move_pct` percent and log a simulated headline. Works while frozen
        (the price stays at its new level), so tests and the evaluation can inject an event."""
        symbol = normalize(ticker)
        if symbol not in TICKERS:
            raise ValueError(f"Unknown ticker: {ticker}")
        move = round(float(move_pct), 1)
        if not 0 < abs(move) <= 50:
            raise ValueError("An event moves a price by more than 0% and at most 50%.")
        now = time.time() if now is None else now
        with self._lock:
            if headline is None:
                templates = HEADLINES_UP if move > 0 else HEADLINES_DOWN
                headline = headline_for(self._rng.choice(templates), symbol, move)
            before = round(self._prices[symbol], 2)
            after = max(MIN_PRICE, round(before * (1 + move / 100), 2))
            self._prices[symbol] = after
            self._record(symbol, now)
            self._event_seq += 1
            event = MarketEvent(self._event_seq, int(now), symbol, move, headline, before, after)
            self._events.append(event)
        logger.info(
            "Simulated market event %s: %s (%+.1f%%, $%.2f to $%.2f)",
            event.id,
            headline,
            move,
            before,
            after,
        )
        return event

    def random_event(self, now: float | None = None) -> MarketEvent | None:
        """A random ticker moves 2-6% either way with a headline; nothing while frozen."""
        if self._frozen:
            return None
        with self._lock:
            symbol = self._rng.choice(list(TICKERS))
            size = self._rng.uniform(*EVENT_MOVE_PCT)
            sign = self._rng.choice((1, -1))
        return self.apply_event(symbol, sign * size, now=now)

    @property
    def last_event_id(self) -> int:
        """The latest event's number (the page fetches headlines when it changes)."""
        return self._event_seq

    def events(
        self,
        tickers: Iterable[str] | None = None,
        hours: float = 24,
        now: float | None = None,
    ) -> list[dict]:
        """The day's simulated events, newest first, optionally for some tickers only."""
        now = time.time() if now is None else now
        wanted = None if tickers is None else {normalize(t) for t in tickers}
        since = now - hours * 3600
        with self._lock:
            events = list(self._events)
        return [
            e.as_dict()
            for e in reversed(events)
            if e.time >= since and (wanted is None or e.ticker in wanted)
        ]

    def unfreeze(self) -> None:
        """Let prices move again."""
        with self._lock:
            self._frozen = False

    def price(self, symbol: str) -> Decimal:
        """One ticker's current price, to the cent."""
        with self._lock:
            return cents(round(self._prices[normalize(symbol)], 2))

    def prices(self) -> dict[str, Decimal]:
        """Every ticker's current price, to the cent."""
        with self._lock:
            return {s: cents(round(p, 2)) for s, p in self._prices.items()}

    def history(self, symbol: str) -> list[tuple[int, float]]:
        """One ticker's 1-minute history: (unix minute, price) pairs."""
        with self._lock:
            return list(self._history[normalize(symbol)])

    def opens(self) -> dict[str, Decimal]:
        """The day's opening price per ticker: the first point of its 1-day history."""
        with self._lock:
            return {s: cents(h[0][1]) for s, h in self._history.items()}

    def day_started(self) -> float:
        """When "today" began, in unix seconds: the earliest first point of the 1-day histories
        (the moment the opening prices are from)."""
        with self._lock:
            return float(min(h[0][0] for h in self._history.values()))

    def quote(self, symbol: str) -> dict:
        """One ticker's quote: price, today's open and change, name and sector."""
        symbol = normalize(symbol)
        with self._lock:
            price = cents(round(self._prices[symbol], 2))
            open_price = cents(self._history[symbol][0][1])
        change = price - open_price
        return {
            "ticker": symbol,
            "name": TICKERS[symbol].name,
            "sector": TICKERS[symbol].sector,
            "price": float(price),
            "open": float(open_price),
            "change": float(change),
            "change_pct": float((change / open_price * 100).quantize(Decimal("0.01"))),
        }

    def snapshot(self) -> list[dict]:
        """Every ticker's quote."""
        return [self.quote(symbol) for symbol in TICKERS]

    async def run(self, interval: float = TICK_SECONDS, speed: float = 1.0) -> None:
        """Tick forever (the app's lifespan runs the fuller app.main.simulate instead)."""
        while True:
            await asyncio.sleep(interval)
            self.tick(interval * speed)


def sim_payload(quotes: list[dict], last_event_id: int | None = None) -> dict:
    """Every price payload carries the SIM label and the server time (for live charts), and
    the id of the latest market event, so the page knows when to fetch new headlines."""
    payload = {"simulated": True, "label": "SIM", "time": int(time.time()), "prices": quotes}
    if last_event_id is not None:
        payload["last_event_id"] = last_event_id
    return payload


async def price_events(
    market: "Market",
    is_disconnected: Callable[[], Awaitable[bool]],
    interval: float = TICK_SECONDS,
    max_events: int | None = None,
    extra: Callable[[], list[tuple[str, object]]] | None = None,
) -> AsyncIterator[str]:
    """Server-sent events with every simulated price, one event per interval. `extra` returns
    more (event name, data) pairs to send each time, such as the visitor's notifications."""
    sent = 0
    while max_events is None or sent < max_events:
        if await is_disconnected():
            break
        payload = sim_payload(market.snapshot(), market.last_event_id)
        yield f"event: prices\ndata: {json.dumps(payload)}\n\n"
        for name, data in extra() if extra else ():
            yield f"event: {name}\ndata: {json.dumps(data)}\n\n"
        sent += 1
        if max_events is None or sent < max_events:
            await asyncio.sleep(interval)


MARKET = Market()


def get_market() -> Market:
    """The shared market (a FastAPI dependency, overridden in tests)."""
    return MARKET
