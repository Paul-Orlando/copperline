import asyncio
import json
import statistics

import pytest

from app.market import HISTORY_MINUTES, Market, price_events
from app.tickers import DEFAULT_WATCHLIST, TICKERS

REQUIRED = ["AAPL", "NVDA", "JPM", "TSLA", "MSFT", "AMZN", "NFLX", "DIS", "F", "PYPL", "VOO"]


def test_ticker_list():
    assert 28 <= len(TICKERS) <= 32
    for symbol in REQUIRED:
        assert symbol in TICKERS
    for t in TICKERS.values():
        assert t.start_price > 0 and t.sector and t.volatility > 0
    assert len(DEFAULT_WATCHLIST) == 10 and set(DEFAULT_WATCHLIST) <= set(TICKERS)


def test_a_day_of_one_minute_history_at_startup():
    m = Market(seed=1, now=1_800_000_000)
    for symbol in TICKERS:
        history = m.history(symbol)
        assert len(history) == HISTORY_MINUTES
        times = [t for t, _ in history]
        assert all(b - a == 60 for a, b in zip(times, times[1:], strict=False))
        assert history[-1][1] == float(m.price(symbol))
        assert all(p > 0 for _, p in history)


def test_ticks_move_prices():
    m = Market(seed=2)
    before = m.prices()
    for _ in range(30):
        m.tick()
    after = m.prices()
    assert sum(before[s] != after[s] for s in TICKERS) > len(TICKERS) // 2
    assert all(p > 0 for p in after.values())


def test_moves_are_realistic():
    m = Market(seed=3)
    start = m.prices()
    for _ in range(600):  # ten minutes of one-second ticks
        m.tick()
    for symbol, price in m.prices().items():
        assert abs(price / start[symbol] - 1) < 0.10, symbol


def test_daily_moves_are_typical_of_real_stocks():
    """A day's change (open to now) is usually 0.5-3%; the most volatile names a little wider."""
    moves: dict[str, list[float]] = {s: [] for s in TICKERS}
    for seed in range(30):
        m = Market(seed=seed)
        for symbol in TICKERS:
            moves[symbol].append(abs(m.quote(symbol)["change_pct"]))
    every = sorted(x for values in moves.values() for x in values)
    assert 0.5 <= statistics.median(every) <= 3.0
    assert every[int(0.9 * len(every))] <= 4.0  # nine days in ten move less than 4%
    assert max(every) < 10.0  # no -9.8% or +10.7% days without a market event
    calm = statistics.median(moves["KO"] + moves["VOO"])
    wild = statistics.median(moves["TSLA"] + moves["NVDA"])
    assert calm < 1.5 and wild > calm and wild <= 3.5


def test_ticks_extend_history_by_minute():
    m = Market(seed=4, now=1_800_000_000)
    m.tick(now=1_800_000_060)
    m.tick(now=1_800_000_070)  # same minute: replaces the last point
    history = m.history("AAPL")
    assert len(history) == HISTORY_MINUTES
    assert history[-1] == (1_800_000_060, float(m.price("AAPL")))


def test_freeze_pins_prices():
    m = Market(seed=5)
    m.freeze({"AAPL": 190, "nvda": 800})
    for _ in range(20):
        m.tick()
    assert m.price("AAPL") == 190 and m.price("NVDA") == 800
    assert m.history("AAPL")[-1][1] == 190.0
    m.unfreeze()
    for _ in range(50):
        m.tick()
    assert m.price("AAPL") != 190


def test_freeze_refuses_unknown_ticker_and_bad_price():
    m = Market(seed=6)
    with pytest.raises(ValueError):
        m.freeze({"ZZZZZ": 10})
    with pytest.raises(ValueError):
        m.freeze({"AAPL": 0})


def test_prices_endpoint_is_labelled_sim(client):
    body = client.get("/api/prices").json()
    assert body["simulated"] is True and body["label"] == "SIM"
    by_ticker = {p["ticker"]: p for p in body["prices"]}
    assert set(by_ticker) == set(TICKERS)
    assert by_ticker["AAPL"]["price"] == 190.0
    assert by_ticker["JPM"]["sector"] == "Financials"


def test_price_stream_events():
    m = Market(seed=8)
    m.freeze({"AAPL": 190})

    async def never_disconnected():
        return False

    async def collect():
        return [e async for e in price_events(m, never_disconnected, interval=0, max_events=2)]

    events = asyncio.run(collect())
    assert len(events) == 2
    for event in events:
        assert event.startswith("event: prices\ndata: ") and event.endswith("\n\n")
        payload = json.loads(event.split("data: ", 1)[1])
        assert payload["label"] == "SIM"
        assert {p["ticker"]: p["price"] for p in payload["prices"]}["AAPL"] == 190.0


def test_price_stream_stops_on_disconnect():
    m = Market(seed=9)

    async def disconnected():
        return True

    async def collect():
        return [e async for e in price_events(m, disconnected, interval=0)]

    assert asyncio.run(collect()) == []


def test_stream_route_is_registered():
    from app.main import app

    assert app.url_path_for("stream_prices") == "/api/stream/prices"
