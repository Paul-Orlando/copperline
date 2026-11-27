"""Limit, stop and stop-limit orders, alerts and notifications: placed, checked on every tick,
filled at the trigger price with Risk run again, cancelled, and kept private per visitor."""

import asyncio
import json

import pytest

from app import orders
from app.db import connect
from app.main import app
from app.market import price_events
from app.settings import get_settings
from app.trading import TRADES_PER_HOUR
from tests.conftest import buy


def place(client, ticker, side, order_type, shares=None, amount=None, limit=None, stop=None):
    body = {"ticker": ticker, "side": side, "order_type": order_type}
    for key, value in (
        ("shares", shares),
        ("amount", amount),
        ("limit_price", limit),
        ("stop_price", stop),
    ):
        if value is not None:
            body[key] = value
    return client.post("/api/orders", json=body)


def db():
    return connect(app.dependency_overrides[get_settings]().db_path)


def tick(market, prices: dict) -> list[dict]:
    """Move prices (frozen market), then run the order check the simulator runs every tick."""
    market.freeze(prices)
    conn = db()
    try:
        return orders.process(conn, market)
    finally:
        conn.close()


def cash(client) -> float:
    return client.get("/api/portfolio").json()["cash"]


def held(client) -> dict:
    return {p["ticker"]: p["quantity"] for p in client.get("/api/portfolio").json()["positions"]}


def open_orders(client) -> list[dict]:
    return client.get("/api/orders/open").json()["orders"]


def history(client) -> list[dict]:
    return client.get("/api/orders/history").json()["orders"]


# --- placing -----------------------------------------------------------------------------------


def test_a_limit_order_waits_open_and_nothing_fills(client):
    res = place(client, "AMZN", "buy", "limit", shares=2, limit=180)  # AMZN is at $185.00
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "open"
    order = body["order"]
    assert (order["ticker"], order["side"], order["type"], order["quantity"]) == (
        "AMZN",
        "buy",
        "limit",
        2.0,
    )
    assert order["limit_price"] == 180.0 and order["status"] == "open"
    assert body["message"] == (
        "Limit order placed: buy 2 AMZN at $180.00 or lower. "
        "It waits in Orders & alerts until the price gets there."
    )
    assert cash(client) == 10000.0 and held(client) == {}
    assert client.get("/api/orders").json()["orders"] == []  # no fills
    assert [o["id"] for o in open_orders(client)] == [order["id"]]


@pytest.mark.parametrize(
    "side, order_type, limit, stop, reason",
    [
        ("buy", "limit", 186, None, "A buy limit must be below the current price ($185.00)"),
        ("sell", "limit", 184, None, "A sell limit must be above the current price ($185.00)"),
        ("buy", "stop", None, 184, "A buy stop must be above the current price ($185.00)"),
        ("sell", "stop", None, 186, "A sell stop must be below the current price ($185.00)"),
        ("buy", "limit", None, None, "Enter a limit price."),
        ("buy", "stop", None, None, "Enter a stop price."),
        ("buy", "limit", -1, None, "The limit price must be above zero."),
        ("buy", "stop_limit", 189, 190, "the limit price must be at or above the stop price"),
        ("sell", "stop_limit", 181, 180, "the limit price must be at or below the stop price"),
        ("buy", "trailing", None, None, "Choose a market, limit, stop or stop-limit order."),
    ],
)
def test_prices_are_checked_with_plain_reasons(client, side, order_type, limit, stop, reason):
    buy(client, "AMZN", shares=1)
    res = place(client, "AMZN", side, order_type, shares=1, limit=limit, stop=stop)
    assert res.status_code == 400
    assert reason in res.json()["error"]
    assert open_orders(client) == []


def test_risk_runs_when_an_order_is_placed(client):
    res = place(client, "NVDA", "buy", "limit", shares=20, limit=700)  # $14,000
    assert res.status_code == 400
    assert res.json()["error"].startswith("Not enough cash: this order costs $14,000.00")
    res = place(client, "NVDA", "sell", "stop", shares=1, stop=700)
    assert "you don't hold any NVDA" in res.json()["error"]
    # Rejections are kept in the order history with the reason.
    assert [o["status"] for o in history(client)] == ["rejected", "rejected"]
    assert open_orders(client) == []


def test_dollar_amount_limit_order_uses_the_limit_price(client):
    order = place(client, "AMZN", "buy", "limit", amount=360, limit=180).json()["order"]
    assert order["quantity"] == 2.0 and order["amount"] == 360.0


def test_preview_checks_a_limit_order(client):
    res = client.post(
        "/api/orders/preview",
        json={
            "ticker": "AMZN",
            "side": "buy",
            "shares": 2,
            "order_type": "limit",
            "limit_price": 180,
        },
    ).json()
    assert res["ok"] is True and res["price"] == 180.0 and res["estimated_total"] == 360.0
    bad = client.post(
        "/api/orders/preview",
        json={
            "ticker": "AMZN",
            "side": "buy",
            "shares": 2,
            "order_type": "limit",
            "limit_price": 190,
        },
    ).json()
    assert bad["ok"] is False and "below the current price" in bad["reason"]
    assert open_orders(client) == []  # a preview places nothing


# --- filling on a tick -------------------------------------------------------------------------


def test_limit_buy_fills_at_the_limit_when_the_price_crosses(client, market):
    place(client, "AMZN", "buy", "limit", shares=2, limit=180)
    assert tick(market, {"AMZN": 181}) == []  # not there yet
    assert open_orders(client) != []
    notices = tick(market, {"AMZN": 179.5})
    assert [n["kind"] for n in notices] == ["order_filled"]
    assert notices[0]["message"] == ("Your limit order filled: bought 2 AMZN at $180.00 ($360.00).")
    assert held(client) == {"AMZN": 2.0} and cash(client) == 9640.0
    assert open_orders(client) == []
    [filled] = client.get("/api/orders").json()["orders"]
    assert (filled["type"], filled["price"], filled["total"]) == ("limit", 180.0, 360.0)
    assert tick(market, {"AMZN": 170}) == []  # fills once


def test_limit_sell_fills_when_the_price_rises(client, market):
    buy(client, "AMZN", shares=4)  # at $185.00
    place(client, "AMZN", "sell", "limit", shares=4, limit=190)
    tick(market, {"AMZN": 189.99})
    assert held(client) == {"AMZN": 4.0}
    tick(market, {"AMZN": 190})
    assert held(client) == {}
    [sold] = [o for o in history(client) if o["side"] == "sell"]
    assert sold["price"] == 190.0 and sold["realized_pnl"] == 20.0


def test_stop_sell_fills_at_the_stop_price(client, market):
    buy(client, "NVDA", shares=5)  # at $800.00
    place(client, "NVDA", "sell", "stop", shares=5, stop=760)
    tick(market, {"NVDA": 761})
    assert held(client) == {"NVDA": 5.0}
    notices = tick(market, {"NVDA": 740})  # gapped past the stop: fills at the trigger price
    assert notices[0]["message"] == "Your stop order filled: sold 5 NVDA at $760.00 ($3,800.00)."
    assert held(client) == {} and cash(client) == 10000.0 - 4000.0 + 3800.0


def test_stop_buy_fills_when_the_price_rises(client, market):
    place(client, "TSLA", "buy", "stop", shares=2, stop=260)
    tick(market, {"TSLA": 259})
    assert held(client) == {}
    tick(market, {"TSLA": 261})
    assert held(client) == {"TSLA": 2.0} and cash(client) == 10000.0 - 520.0


def test_stop_limit_fills_at_the_stop_within_the_limit(client, market):
    place(client, "TSLA", "buy", "stop_limit", shares=1, stop=260, limit=262)
    tick(market, {"TSLA": 261})
    [filled] = client.get("/api/orders").json()["orders"]
    assert filled["price"] == 260.0 and filled["type"] == "stop_limit"


def test_stop_limit_that_gaps_past_its_limit_waits_as_a_limit(client, market):
    place(client, "TSLA", "buy", "stop_limit", shares=1, stop=260, limit=262)
    tick(market, {"TSLA": 270})  # stop reached, but above the limit: no fill
    [waiting] = open_orders(client)
    assert waiting["triggered"] is True and held(client) == {}
    tick(market, {"TSLA": 265})
    assert held(client) == {}
    tick(market, {"TSLA": 261.5})  # back within the limit: fills at the limit
    [filled] = client.get("/api/orders").json()["orders"]
    assert filled["price"] == 262.0


def test_risk_runs_again_at_the_fill(client, market):
    # Two limit buys that each fit the cash alone; the first fill leaves too little for the next.
    assert place(client, "MSFT", "buy", "limit", shares=11, limit=410).status_code == 200
    assert place(client, "AAPL", "buy", "limit", shares=25, limit=185).status_code == 200
    buy(client, "JPM", shares=10)  # $1,950 at market meanwhile
    notices = tick(market, {"MSFT": 405, "AAPL": 180})
    kinds = {("MSFT" if "MSFT" in n["message"] else "AAPL"): n["kind"] for n in notices}
    assert kinds == {"MSFT": "order_filled", "AAPL": "order_failed"}
    failed = next(n for n in notices if n["kind"] == "order_failed")
    assert failed["message"].startswith(
        "Your limit order to buy 25 AAPL reached $185.00 but didn't fill. Not enough cash"
    )
    [aapl] = [o for o in history(client) if o["ticker"] == "AAPL"]
    assert aapl["status"] == "failed"
    assert aapl["reason"].startswith("Risk check at the fill: Not enough cash: this order costs")
    assert "AAPL" not in held(client)


def test_stop_fails_at_the_fill_if_the_shares_were_sold(client, market):
    buy(client, "NVDA", shares=5)
    place(client, "NVDA", "sell", "stop", shares=5, stop=760)
    client.post("/api/orders", json={"ticker": "NVDA", "side": "sell", "shares": 5})
    notices = tick(market, {"NVDA": 750})
    assert notices[0]["kind"] == "order_failed"
    assert "Not enough shares: you don't hold any NVDA." in notices[0]["message"]
    assert cash(client) == 10000.0  # bought and sold at $800.00


# --- cancelling --------------------------------------------------------------------------------


def test_cancel_from_the_open_orders_list(client, market):
    order = place(client, "AMZN", "buy", "limit", shares=2, limit=180).json()["order"]
    res = client.delete(f"/api/orders/{order['id']}")
    assert res.status_code == 200
    assert res.json()["message"] == "Cancelled: buy 2 AMZN at $180.00 or lower."
    assert open_orders(client) == []
    assert history(client)[0]["status"] == "cancelled"
    tick(market, {"AMZN": 170})
    assert held(client) == {}  # a cancelled order never fills
    again = client.delete(f"/api/orders/{order['id']}")
    assert again.status_code == 409 and "already cancelled" in again.json()["error"]


def test_a_filled_order_cant_be_cancelled(client, market):
    order = place(client, "AMZN", "buy", "limit", shares=1, limit=180).json()["order"]
    tick(market, {"AMZN": 179})
    res = client.delete(f"/api/orders/{order['id']}")
    assert res.status_code == 409 and "already filled" in res.json()["error"]


def test_placing_an_order_counts_towards_the_trade_limit(client):
    for _ in range(TRADES_PER_HOUR):
        assert place(client, "F", "buy", "limit", shares=1, limit=1).status_code in (200, 400)
    res = place(client, "F", "buy", "limit", shares=1, limit=1)
    assert res.status_code == 429


def test_open_order_limit(client, monkeypatch):
    monkeypatch.setattr(orders, "MAX_OPEN_ORDERS", 2)
    assert place(client, "F", "buy", "limit", shares=1, limit=5).status_code == 200
    assert place(client, "F", "buy", "limit", shares=1, limit=5).status_code == 200
    res = place(client, "F", "buy", "limit", shares=1, limit=5)
    assert res.status_code == 400 and "up to 2 open orders" in res.json()["error"]


# --- alerts ------------------------------------------------------------------------------------


def alert(client, ticker, condition, price):
    return client.post(
        "/api/alerts", json={"ticker": ticker, "condition": condition, "price": price}
    )


def test_alert_triggers_once(client, market):
    res = alert(client, "TSLA", "above", 260)
    assert res.status_code == 201
    assert res.json()["message"] == "Alert set: TSLA above $260.00. It triggers once."
    assert tick(market, {"TSLA": 259.99}) == []
    notices = tick(market, {"TSLA": 260.4})
    assert [n["message"] for n in notices] == [
        "Price alert: TSLA is above $260.00 ($260.40 now, simulated)."
    ]
    assert tick(market, {"TSLA": 265}) == []  # never again
    [a] = client.get("/api/alerts").json()["alerts"]
    assert a["status"] == "triggered" and a["triggered_price"] == 260.4
    assert cash(client) == 10000.0 and held(client) == {}  # alerts never trade


def test_below_alert_and_delete(client, market):
    a = alert(client, "NVDA", "below", 750).json()["alert"]
    other = alert(client, "AAPL", "above", 200).json()["alert"]
    assert client.delete(f"/api/alerts/{other['id']}").status_code == 200
    assert client.delete(f"/api/alerts/{other['id']}").status_code == 404
    notices = tick(market, {"NVDA": 749, "AAPL": 210})
    assert [n["message"].split(":")[1].split()[0] for n in notices] == ["NVDA"]
    assert [x["id"] for x in client.get("/api/alerts").json()["alerts"]] == [a["id"]]


@pytest.mark.parametrize(
    "ticker, condition, price, reason",
    [
        ("TSLA", "above", 240, "TSLA is already at or above $240.00 ($250.00 now)."),
        ("TSLA", "below", 260, "TSLA is already at or below $260.00 ($250.00 now)."),
        ("TSLA", "sideways", 260, "An alert is for a price above or below a level."),
        ("TSLA", "above", 0, "The alert price must be above zero."),
        ("ZZZZ", "above", 10, "ZZZZ"),
    ],
)
def test_alert_validation(client, ticker, condition, price, reason):
    res = alert(client, ticker, condition, price)
    assert res.status_code == 400 and reason in res.json()["error"]


# --- notifications -----------------------------------------------------------------------------


def test_notifications_are_delivered_once(client, market):
    alert(client, "TSLA", "above", 260)
    tick(market, {"TSLA": 261})
    conn = db()
    user_id = conn.execute("SELECT user_id FROM users").fetchone()[0]
    try:
        first = orders.take_notifications(conn, user_id)
        assert [n["kind"] for n in first] == ["alert"]
        assert orders.take_notifications(conn, user_id) == []
    finally:
        conn.close()


def test_the_stream_carries_this_visitors_notices(client, market):
    alert(client, "TSLA", "above", 260)
    tick(market, {"TSLA": 261})
    conn = db()
    user_id = conn.execute("SELECT user_id FROM users").fetchone()[0]

    async def never():
        return False

    def extra():
        found = orders.take_notifications(conn, user_id)
        return [("notices", {"notices": found})] if found else []

    async def collect():
        gen = price_events(market, never, interval=0, max_events=2, extra=extra)
        return [e async for e in gen]

    events = asyncio.run(collect())
    conn.close()
    names = [e.split("\n")[0] for e in events]
    assert names == ["event: prices", "event: notices", "event: prices"]
    notice = json.loads(events[1].split("data: ", 1)[1])
    assert notice["notices"][0]["message"].startswith("Price alert: TSLA is above $260.00")


# --- privacy and reset -------------------------------------------------------------------------


def test_orders_and_alerts_are_private(make_client, market):
    alice, bob = make_client(), make_client()
    order = place(alice, "AMZN", "buy", "limit", shares=2, limit=180).json()["order"]
    mine = alert(alice, "TSLA", "above", 260).json()["alert"]
    bob.get("/api/portfolio")
    assert open_orders(bob) == [] and history(bob) == []
    assert bob.get("/api/alerts").json()["alerts"] == []
    assert bob.delete(f"/api/orders/{order['id']}").status_code == 404
    assert bob.delete(f"/api/alerts/{mine['id']}").status_code == 404
    assert [o["id"] for o in open_orders(alice)] == [order["id"]]
    # Filling Alice's order touches only Alice's portfolio.
    tick(market, {"AMZN": 179, "TSLA": 261})
    assert held(alice) == {"AMZN": 2.0} and held(bob) == {}
    assert cash(bob) == 10000.0
    conn = db()
    try:
        rows = conn.execute("SELECT DISTINCT user_id FROM notifications").fetchall()
        assert len(rows) == 1  # only Alice was told
    finally:
        conn.close()


def test_reset_clears_open_orders_and_alerts(client, market):
    place(client, "AMZN", "buy", "limit", shares=2, limit=180)
    alert(client, "TSLA", "above", 260)
    client.post("/api/portfolio/reset", json={"confirm": True})
    assert open_orders(client) == [] and client.get("/api/alerts").json()["alerts"] == []
    tick(market, {"AMZN": 170, "TSLA": 270})
    assert held(client) == {}
