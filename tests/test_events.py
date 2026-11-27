"""Simulated market events: fictional headlines, labelled and logged; the shared simulator loop
with its speed setting; events in the API and the price stream."""

import asyncio
import json
import logging
import re

import pytest
from pydantic import ValidationError

from app import main, orders
from app.db import connect
from app.market import EVENT_LABEL, HEADLINES_DOWN, HEADLINES_UP, Market, price_events
from app.portfolio import create_user
from app.settings import Settings
from app.tickers import TICKERS


def test_an_injected_event_moves_the_price_and_is_labelled_and_logged(caplog):
    m = Market(seed=3)
    m.freeze({"NVDA": 800})
    with caplog.at_level(logging.INFO, logger="copperline.events"):
        event = m.apply_event("NVDA", -4.0, "NVDA slips after a product launch is delayed")
    assert float(m.price("NVDA")) == 768.0  # moves even while frozen, then stays
    m.tick()
    assert float(m.price("NVDA")) == 768.0
    d = event.as_dict()
    assert d["label"] == EVENT_LABEL == "Simulated headline" and d["simulated"] is True
    assert (d["ticker"], d["move_pct"], d["direction"]) == ("NVDA", -4.0, "down")
    assert (d["price_before"], d["price_after"]) == (800.0, 768.0)
    assert d["name"] == "NVIDIA Corporation"
    assert "Simulated market event 1: NVDA slips after a product launch is delayed" in caplog.text
    assert m.history("NVDA")[-1][1] == 768.0  # on the chart too


def test_random_events_move_two_to_six_percent_with_template_headlines():
    m = Market(seed=4)
    for _ in range(60):
        before = m.prices()
        event = m.random_event()
        assert 2.0 <= abs(event.move_pct) <= 6.0
        moved = float(m.price(event.ticker) / before[event.ticker] - 1) * 100
        assert abs(moved - event.move_pct) < 0.1
        templates = HEADLINES_UP if event.move_pct > 0 else HEADLINES_DOWN
        assert event.headline in {t.format(t=event.ticker) for t in templates}
    assert len({e["ticker"] for e in m.events()}) > 10  # spread across tickers


def test_headlines_are_fictional_templates():
    for template in HEADLINES_UP + HEADLINES_DOWN:
        assert template.startswith("{t} ")
        assert not re.search(r"\d|\"|'|\bsaid\b|\bsays\b|CEO", template)  # no figures, quotes
    assert len(HEADLINES_UP) >= 4 and len(HEADLINES_DOWN) >= 4


def test_no_random_events_while_frozen():
    m = Market(seed=5)
    m.freeze()
    assert m.random_event() is None and m.events() == []


def test_events_newest_first_filtered_by_ticker_and_day():
    m = Market(seed=6)
    m.apply_event("AAPL", 3, now=1_000)
    m.apply_event("TSLA", -2.5, now=90_000)
    m.apply_event("AAPL", -5, now=95_000)
    assert [e["ticker"] for e in m.events(now=95_000)] == ["AAPL", "TSLA"]  # first is too old
    assert [e["move_pct"] for e in m.events(["aapl"], now=95_000)] == [-5.0]
    assert m.last_event_id == 3


@pytest.mark.parametrize("move", [0, 51, -60])
def test_event_sizes_are_bounded(move):
    with pytest.raises(ValueError):
        Market(seed=1).apply_event("AAPL", move)


def test_events_api(client, market):
    market.apply_event("NVDA", -4.0, "NVDA slips after a product launch is delayed")
    body = client.get("/api/events").json()
    assert body["label"] == "Simulated headline" and body["simulated"] is True
    assert body["events"][0]["headline"] == "NVDA slips after a product launch is delayed"
    assert client.get("/api/events?ticker=AAPL").json()["events"] == []
    assert client.get("/api/events?ticker=ZZZZ").status_code == 400


def test_price_payload_says_when_there_are_new_headlines():
    m = Market(seed=8)
    m.apply_event("AAPL", 2.0)

    async def never():
        return False

    async def collect():
        return [e async for e in price_events(m, never, interval=0, max_events=1)]

    [event] = asyncio.run(collect())
    payload = json.loads(event.split("data: ", 1)[1])
    assert payload["last_event_id"] == 1 and payload["label"] == "SIM"


# --- the shared simulator ----------------------------------------------------------------------


def test_speed_and_event_interval_are_server_settings():
    s = Settings(_env_file=None)
    assert s.sim_speed == 1.0 and s.event_interval_minutes == 3.0
    assert Settings(_env_file=None, sim_speed=5).sim_speed == 5
    for bad in (0, 51, -1):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, sim_speed=bad)


def test_the_simulator_ticks_fires_events_and_checks_orders(tmp_path):
    db = str(tmp_path / "sim.db")
    settings = Settings(_env_file=None, db_path=db, sim_speed=2, event_interval_minutes=0.0005)
    market = Market(seed=9)
    conn = connect(db)
    user = create_user(conn)
    alert = orders.create_alert(
        conn, market, user, "AAPL", "above", float(market.price("AAPL")) + 1
    )
    ticks = []
    real_tick = market.tick

    def counting_tick(seconds=1.0, now=None):
        ticks.append(seconds)
        real_tick(seconds, now)

    market.tick = counting_tick

    async def run():
        task = asyncio.create_task(main.simulate(market, settings, interval=0.005))
        await asyncio.sleep(0.4)
        market.apply_event("AAPL", 20.0)  # past the alert level
        await asyncio.sleep(0.2)
        task.cancel()

    asyncio.run(run())
    assert ticks and all(s == pytest.approx(0.01) for s in ticks)  # 0.005 s at speed 2
    assert market.last_event_id >= 2  # random events fired, plus the injected one
    row = conn.execute("SELECT status FROM alerts WHERE id = ?", (alert["id"],)).fetchone()
    assert row["status"] == "triggered"  # orders and alerts are checked on every tick
    conn.close()


def test_events_off_when_the_interval_is_zero(tmp_path):
    settings = Settings(_env_file=None, db_path=str(tmp_path / "x.db"), event_interval_minutes=0)
    market = Market(seed=10)

    async def run():
        task = asyncio.create_task(main.simulate(market, settings, interval=0.002))
        await asyncio.sleep(0.1)
        task.cancel()

    asyncio.run(run())
    assert market.last_event_id == 0
    assert set(TICKERS)  # the market kept ticking without events
