import pytest

from tests.conftest import buy, sell


def rejected(res) -> str:
    assert res.status_code == 400, res.text
    body = res.json()
    assert body["status"] == "rejected"
    return body["error"]


def cash(client) -> float:
    return client.get("/api/portfolio").json()["cash"]


def test_not_enough_cash(eval_client):
    # Evaluation question 31: 3 TSLA at $250 needs $750, cash is $550.
    reason = rejected(buy(eval_client, "TSLA", shares=3))
    assert "Not enough cash" in reason
    assert "$750.00" in reason and "$550.00" in reason
    assert cash(eval_client) == 550.0


def test_not_enough_shares(eval_client):
    # Evaluation question 32: holds 5 NVDA.
    reason = rejected(sell(eval_client, "NVDA", 10))
    assert reason == "Not enough shares: you hold 5 NVDA."
    nvda = next(
        p for p in eval_client.get("/api/portfolio").json()["positions"] if p["ticker"] == "NVDA"
    )
    assert nvda["quantity"] == 5.0


def test_selling_a_ticker_not_held(client):
    assert rejected(sell(client, "TSLA", 1)) == "Not enough shares: you don't hold any TSLA."


@pytest.mark.parametrize("qty", [0, -1, -0.5])
def test_zero_or_negative_shares(client, qty):
    assert rejected(buy(client, "AAPL", shares=qty)) == "The quantity must be above zero."
    assert cash(client) == 10000.0


@pytest.mark.parametrize("amount", [0, -200])
def test_zero_or_negative_amount(client, amount):
    assert rejected(buy(client, "AAPL", amount=amount)) == "The quantity must be above zero."


def test_quantity_that_rounds_to_zero(client):
    reason = rejected(buy(client, "AAPL", shares=0.00001))
    assert "above zero" in reason


@pytest.mark.parametrize("ticker", ["ZZZZZ", "zzzzz", "GME"])
def test_unknown_ticker(client, ticker):
    reason = rejected(buy(client, ticker, shares=1))
    assert reason.startswith(f"{ticker.upper()} isn't available")
    assert client.get("/api/portfolio").json()["positions"] == []


def test_unknown_ticker_not_echoed_if_not_a_ticker(client):
    reason = rejected(buy(client, "<script>", shares=1))
    assert "<script>" not in reason
    assert "That ticker isn't available" in reason


def test_over_position_limit(client):
    # $6,000 of AAPL out of $10,000 would be 60% of the portfolio.
    reason = rejected(buy(client, "AAPL", amount=6000))
    assert "Over the position limit" in reason
    assert "60.00%" in reason and "50%" in reason
    assert cash(client) == 10000.0


def test_position_limit_counts_existing_shares(client):
    assert buy(client, "AAPL", amount=4000).status_code == 200
    reason = rejected(buy(client, "AAPL", amount=1500))
    assert "Over the position limit" in reason


def test_under_position_limit_fills(client):
    assert buy(client, "AAPL", amount=4000).status_code == 200


def test_bad_side(client):
    res = client.post("/api/orders", json={"ticker": "AAPL", "side": "short", "shares": 1})
    assert rejected(res) == "Choose buy or sell."


def test_shares_and_amount_together(client):
    res = client.post(
        "/api/orders", json={"ticker": "AAPL", "side": "buy", "shares": 1, "amount": 100}
    )
    assert "not both" in rejected(res)


def test_neither_shares_nor_amount(client):
    res = client.post("/api/orders", json={"ticker": "AAPL", "side": "buy"})
    assert "either a number of shares or a dollar amount" in rejected(res)


def test_rejections_are_recorded(client, tmp_path):
    import sqlite3

    rejected(buy(client, "ZZZZZ", shares=1))
    with sqlite3.connect(tmp_path / "test.db") as conn:
        rows = conn.execute("SELECT status, reason FROM orders").fetchall()
    assert rows and rows[0][0] == "rejected" and "isn't available" in rows[0][1]
