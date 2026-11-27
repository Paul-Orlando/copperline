import pytest

from app.trading import TRADES_PER_HOUR
from tests.conftest import buy, sell


def positions(client) -> dict:
    return {p["ticker"]: p for p in client.get("/api/portfolio").json()["positions"]}


def test_eval_portfolio_through_the_api(eval_client):
    p = eval_client.get("/api/portfolio").json()
    assert p["simulated"] is True and p["label"] == "SIM"
    assert p["cash"] == 550.0
    assert p["total_value"] == 10350.0
    assert p["unrealized_pnl"] == 350.0
    assert positions(eval_client)["NVDA"]["weight_pct"] == 38.65
    assert p["worst"]["ticker"] == "JPM"


def test_market_buy_by_shares(client):
    res = buy(client, "AAPL", shares=2)
    assert res.status_code == 200
    order = res.json()["order"]
    assert order == {
        "id": order["id"],
        "ticker": "AAPL",
        "side": "buy",
        "type": "market",
        "quantity": 2.0,
        "price": 190.0,
        "total": 380.0,
        "realized_pnl": None,
        "status": "filled",
    }
    assert res.json()["portfolio"]["cash"] == 9620.0


def test_dollar_amount_order(client):
    # $200 of AMZN at $185 = 1.0811 shares (evaluation question 3).
    res = buy(client, "AMZN", amount=200)
    assert res.status_code == 200
    order = res.json()["order"]
    assert order["quantity"] == 1.0811
    assert order["price"] == 185.0
    assert order["total"] == 200.0
    assert positions(client)["AMZN"]["quantity"] == 1.0811
    assert client.get("/api/portfolio").json()["cash"] == 9800.0


def test_fractional_shares_rounded_to_four_places(client):
    res = buy(client, "AAPL", shares=0.123456)
    assert res.json()["order"]["quantity"] == 0.1235


def test_ticker_is_case_insensitive(client):
    assert buy(client, " aapl ", shares=1).json()["order"]["ticker"] == "AAPL"


def test_sell_half_then_all(eval_client):
    res = sell(eval_client, "NVDA", 2.5)
    assert res.status_code == 200
    assert res.json()["order"]["realized_pnl"] == 100.0  # 2.5 x ($800 - $760)
    assert positions(eval_client)["NVDA"]["quantity"] == 2.5
    assert sell(eval_client, "NVDA", 2.5).status_code == 200
    assert "NVDA" not in positions(eval_client)
    assert eval_client.get("/api/portfolio").json()["cash"] == 550.0 + 4000.0


def test_average_cost_updates_on_second_buy(client, market):
    market.freeze({"AAPL": 100})
    buy(client, "AAPL", shares=10)
    market.freeze({"AAPL": 200})
    buy(client, "AAPL", shares=10)
    assert positions(client)["AAPL"]["avg_cost"] == 150.0


def test_fill_uses_current_simulated_price(client, market):
    market.freeze({"TSLA": 251.37})
    assert buy(client, "TSLA", shares=1).json()["order"]["price"] == 251.37


def test_trade_limit_per_hour(client):
    for _ in range(TRADES_PER_HOUR):
        assert buy(client, "F", shares=1).status_code == 200
    res = buy(client, "F", shares=1)
    assert res.status_code == 429
    assert "40 trades an hour" in res.json()["error"]


def test_reset_does_not_reset_the_trade_limit(client):
    for _ in range(TRADES_PER_HOUR - 1):
        assert buy(client, "F", shares=1).status_code == 200
    res = client.post("/api/portfolio/reset", json={"confirm": True})
    assert res.status_code == 200 and res.json()["cash"] == 10000.0
    assert client.get("/api/orders").json()["orders"] == []  # history cleared
    assert buy(client, "F", shares=1).status_code == 200  # the 40th
    res = buy(client, "F", shares=1)
    assert res.status_code == 429 and "40 trades an hour" in res.json()["error"]
    # Resetting again doesn't open the door either.
    client.post("/api/portfolio/reset", json={"confirm": True})
    assert buy(client, "F", shares=1).status_code == 429


def test_rejected_orders_count_towards_the_limit(client):
    for _ in range(TRADES_PER_HOUR):
        assert buy(client, "ZZZZ", shares=1).status_code == 400
    assert buy(client, "F", shares=1).status_code == 429


@pytest.mark.parametrize(
    "body",
    [
        {"ticker": "AAPL", "side": "buy", "shares": "lots"},
        {"ticker": "AAPL", "side": "buy", "shares": 1, "extra": True},
        {"side": "buy", "shares": 1},
    ],
)
def test_malformed_order_gets_plain_json_error(client, body):
    res = client.post("/api/orders", json=body)
    assert res.status_code == 422
    assert res.json()["error"].startswith("Check the request:")
