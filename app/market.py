"""Simulated market: random price moves per ticker and a day of 1-minute history.

Prices are simulated. On startup each ticker gets 24 hours of 1-minute history ending at its
starting price, so charts are never empty. `freeze` pins prices for tests and the evaluation.
"""

import asyncio
import json
import math
import random
import threading
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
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


def _sigma(volatility: float, seconds: float) -> float:
    return volatility * math.sqrt(seconds / SECONDS_PER_TRADING_YEAR)


class Market:
    def __init__(self, seed: int | None = None, now: float | None = None):
        self._rng = random.Random(seed)
        self._lock = threading.Lock()
        self._frozen = False
        now = time.time() if now is None else now
        self._prices: dict[str, float] = {}
        self._history: dict[str, deque[tuple[int, float]]] = {}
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
        return self._frozen

    def tick(self, seconds: float = TICK_SECONDS, now: float | None = None) -> None:
        """Move every price by one random step; does nothing while frozen."""
        now = time.time() if now is None else now
        with self._lock:
            if self._frozen:
                return
            for symbol, ticker in TICKERS.items():
                sigma = _sigma(ticker.volatility, seconds)
                step = math.exp(self._rng.gauss(-0.5 * sigma * sigma, sigma))
                self._prices[symbol] = max(MIN_PRICE, self._prices[symbol] * step)
                self._record(symbol, now)

    def _record(self, symbol: str, now: float) -> None:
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

    def unfreeze(self) -> None:
        with self._lock:
            self._frozen = False

    def price(self, symbol: str) -> Decimal:
        with self._lock:
            return cents(round(self._prices[normalize(symbol)], 2))

    def prices(self) -> dict[str, Decimal]:
        with self._lock:
            return {s: cents(round(p, 2)) for s, p in self._prices.items()}

    def history(self, symbol: str) -> list[tuple[int, float]]:
        with self._lock:
            return list(self._history[normalize(symbol)])

    def opens(self) -> dict[str, Decimal]:
        """The day's opening price per ticker: the first point of its 1-day history."""
        with self._lock:
            return {s: cents(h[0][1]) for s, h in self._history.items()}

    def quote(self, symbol: str) -> dict:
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
        return [self.quote(symbol) for symbol in TICKERS]

    async def run(self, interval: float = TICK_SECONDS) -> None:
        while True:
            await asyncio.sleep(interval)
            self.tick(interval)


def sim_payload(quotes: list[dict]) -> dict:
    """Every price payload carries the SIM label and the server time (for live charts)."""
    return {"simulated": True, "label": "SIM", "time": int(time.time()), "prices": quotes}


async def price_events(
    market: "Market",
    is_disconnected: Callable[[], Awaitable[bool]],
    interval: float = TICK_SECONDS,
    max_events: int | None = None,
) -> AsyncIterator[str]:
    """Server-sent events with every simulated price, one event per interval."""
    sent = 0
    while max_events is None or sent < max_events:
        if await is_disconnected():
            break
        yield f"event: prices\ndata: {json.dumps(sim_payload(market.snapshot()))}\n\n"
        sent += 1
        if max_events is None or sent < max_events:
            await asyncio.sleep(interval)


MARKET = Market()


def get_market() -> Market:
    return MARKET
