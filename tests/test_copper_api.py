"""Copper over HTTP with a fake model: cards, approve and decline, limits, isolation, audit."""

import re

import pytest

from app.copper_api import copper_client
from app.main import app
from tests.conftest import buy
from tests.fakes import FakeModel, Status, ai_settings, proposal, reply


def say(client, message: str):
    return client.post("/api/copper/messages", json={"message": message})


def portfolio(client) -> dict:
    return client.get("/api/portfolio").json()


def card_of(response) -> dict:
    [card] = response.json()["turn"]["cards"]
    return card


def test_a_message_makes_a_card_and_nothing_fills(client, copper_model):
    before = portfolio(client)
    res = say(client, "Buy 2 AAPL")
    assert res.status_code == 200
    turn = res.json()["turn"]
    assert turn["reply"].startswith("I've set up a card")
    card = card_of(res)
    assert (card["kind"], card["ticker"], card["side"], card["quantity"]) == (
        "trade",
        "AAPL",
        "buy",
        2.0,
    )
    assert card["status"] == "proposed" and card["risk_ok"] is True
    assert card["estimated_total"] == 380.0 and card["name"] == "Apple Inc."
    assert portfolio(client) == before
    assert client.get("/api/orders").json()["orders"] == []
    # The conversation is stored for this visitor.
    assert [t["message"] for t in client.get("/api/copper").json()["turns"]] == ["Buy 2 AAPL"]


def test_approve_fills_through_the_engine(client, copper_model):
    card = card_of(say(client, "Buy 2 AAPL"))
    res = client.post(f"/api/copper/cards/{card['id']}/approve")
    assert res.status_code == 200
    body = res.json()
    assert body["card"]["status"] == "approved" and body["card"]["order_id"] == body["order"]["id"]
    assert body["message"] == "Bought 2 AAPL at $190.00 ($380.00)."
    assert body["portfolio"]["cash"] == 9620.0
    assert [o["ticker"] for o in client.get("/api/orders").json()["orders"]] == ["AAPL"]
    # A second approval can't fill it again.
    again = client.post(f"/api/copper/cards/{card['id']}/approve")
    assert again.status_code == 409 and "already approved" in again.json()["error"]
    assert len(client.get("/api/orders").json()["orders"]) == 1


def test_approve_runs_risk_again(client, copper_model, market):
    card = card_of(say(client, "Buy 20 AAPL"))  # $3,800: fine when proposed
    assert card["risk_ok"] is True
    # Spend $6,570 with the order ticket meanwhile, leaving $3,430.
    assert buy(client, "MSFT", shares=11).status_code == 200
    assert buy(client, "JPM", shares=10).status_code == 200
    res = client.post(f"/api/copper/cards/{card['id']}/approve")
    assert res.status_code == 200
    body = res.json()
    assert body["card"]["status"] == "failed"
    assert "Not enough cash" in body["card"]["reason"] and body["message"].startswith("Not traded")
    assert "AAPL" not in {p["ticker"] for p in body["portfolio"]["positions"]}


def test_approve_a_card_risk_rejected_when_proposed(eval_client, copper_model):
    card = card_of(say(eval_client, "Buy 3 TSLA"))
    assert card["risk_ok"] is False and "Not enough cash" in card["risk_reason"]
    res = eval_client.post(f"/api/copper/cards/{card['id']}/approve")
    assert res.json()["card"]["status"] == "failed"
    assert portfolio(eval_client)["cash"] == 550.0


def test_decline_changes_nothing(client, copper_model):
    card = card_of(say(client, "Buy 2 AAPL"))
    before = portfolio(client)
    res = client.post(f"/api/copper/cards/{card['id']}/decline")
    assert res.status_code == 200
    assert res.json()["card"]["status"] == "declined"
    assert res.json()["message"] == "Declined. Nothing was changed."
    assert portfolio(client) == before
    assert client.post(f"/api/copper/cards/{card['id']}/approve").status_code == 409
    assert portfolio(client) == before


def test_watchlist_cards(client, copper_model):
    card = card_of(say(client, "Add PYPL"))
    assert card["kind"] == "watchlist" and card["action"] == "add"
    assert "PYPL" not in [w["ticker"] for w in client.get("/api/watchlist").json()["watchlist"]]
    res = client.post(f"/api/copper/cards/{card['id']}/approve")
    assert res.json()["card"]["status"] == "approved" and res.json()["watchlist_changed"] is True
    assert "PYPL" in [w["ticker"] for w in client.get("/api/watchlist").json()["watchlist"]]

    remove = card_of(say(client, "Remove PYPL"))
    client.delete("/api/watchlist/PYPL")  # removed by hand before approving
    res = client.post(f"/api/copper/cards/{remove['id']}/approve")
    assert res.json()["card"]["status"] == "failed"
    assert "not on your watchlist" in res.json()["card"]["reason"]


def test_auto_execute_switch(client, copper_model):
    assert client.get("/api/copper").json()["auto_execute"] is False  # off by default
    assert client.post("/api/copper/auto-execute", json={"on": True}).json() == {
        "auto_execute": True
    }
    card = card_of(say(client, "Buy 2 AAPL"))
    assert card["status"] == "approved" and card["auto"] is True and card["order_id"]
    assert portfolio(client)["cash"] == 9620.0

    over = card_of(say(client, "Buy 20 AAPL"))  # $3,800 is over the $2,500 cap
    assert over["status"] == "proposed" and "cap" in over["note"]
    client.post("/api/copper/auto-execute", json={"on": False})
    assert card_of(say(client, "Buy 1 AAPL"))["status"] == "proposed"


def test_fallback_message_on_provider_error(client, make_client):
    model = FakeModel(Status(503, "Provider returned error"))
    app.dependency_overrides[copper_client] = lambda: model.client(ai_settings())
    res = say(client, "Buy 1 TSLA")
    turn = res.json()["turn"]
    assert turn["reply"].startswith("The AI is unavailable right now; nothing was traded.")
    assert turn["fallback"] is True
    assert card_of(res)["status"] == "proposed"
    assert client.get("/api/orders").json()["orders"] == []


def test_no_api_key_uses_the_fallback(client):
    res = say(client, "What's my cash?")
    assert res.json()["turn"]["reply"].startswith("The AI is unavailable right now")


def test_visitor_message_limit(client, copper_model):
    # COPPER_MESSAGES_PER_HOUR defaults to 10 for the public demo.
    for left in range(9, -1, -1):
        res = say(client, "hello")
        assert res.status_code == 200 and res.json()["limits"]["remaining"] == left
    res = say(client, "hello")
    assert res.status_code == 429
    assert "limit of 10 messages to Copper an hour" in res.json()["error"]
    assert len(copper_model.requests) == 10  # the limited message never reached the model


def test_the_copper_limit_is_a_setting(make_client, copper_model):
    client = make_client(copper_messages_per_hour=2)
    assert say(client, "a").status_code == 200 and say(client, "b").status_code == 200
    assert say(client, "c").status_code == 429


def test_address_backstop(make_client, copper_model):
    # Same address, separate guest sessions (each client installs the same settings).
    visitors = [make_client(ai_messages_per_address_per_hour=4) for _ in range(3)]
    codes = [say(v, "hello").status_code for v in visitors for _ in range(2)]
    assert codes == [200, 200, 200, 200, 429, 429]
    assert "too many messages from your network" in say(visitors[0], "hi").json()["error"]


def test_message_validation(client, copper_model):
    assert client.post("/api/copper/messages", json={"message": ""}).status_code == 422
    assert client.post("/api/copper/messages", json={"message": "x" * 1001}).status_code == 422
    assert client.post("/api/copper/messages", json={"message": "   "}).status_code == 400
    assert copper_model.requests == []


def test_cards_and_turns_are_private(make_client, copper_model):
    alice, bob = make_client(), make_client()
    card = card_of(say(alice, "Buy 2 AAPL"))
    turn_id = card["turn_id"]
    assert bob.get("/api/copper").json()["turns"] == []
    assert bob.post(f"/api/copper/cards/{card['id']}/approve").status_code == 404
    assert bob.post(f"/api/copper/cards/{card['id']}/decline").status_code == 404
    assert bob.get(f"/api/copper/turns/{turn_id}/details").status_code == 404
    assert alice.get("/api/copper").json()["turns"][0]["cards"][0]["status"] == "proposed"
    # Bob's own conversation history doesn't include Alice's messages.
    say(bob, "hello")
    sent = copper_model.bodies[-1]["messages"]
    assert [m["content"] for m in sent[1:]] == ["hello"]
    assert "Buy 2 AAPL" not in sent[0]["content"]


def test_history_goes_with_the_next_message(client, copper_model):
    say(client, "hello")
    say(client, "Buy 1 AAPL")
    roles = [m["role"] for m in copper_model.bodies[-1]["messages"]]
    assert roles == ["system", "user", "assistant", "user"]


def test_why_did_copper_do_that(client, copper_model):
    card = card_of(say(client, "Buy 2 AAPL"))
    client.post(f"/api/copper/cards/{card['id']}/decline")
    res = client.get(f"/api/copper/turns/{card['turn_id']}/details")
    assert res.status_code == 200
    body = res.json()
    sections = {s["title"]: " ".join(s["items"]) for s in body["sections"]}
    assert list(sections) == [
        "What Copper was given",
        "The AI call",
        "Checks",
        "Order cards",
        "What changed",
    ]
    assert "cash $10,000.00" in sections["What Copper was given"]
    assert "Auto-execute was off" in sections["What Copper was given"]
    assert "openai/gpt-oss-120b, served by Cerebras" in sections["The AI call"]
    tokens_in = copper_model.reported_prompt_tokens[0]
    assert f"{tokens_in:,} tokens in, 80 out, $0.0004" in sections["The AI call"]
    assert "prompt tokens were sent" in sections["The AI call"]
    assert re.search(r"Prompt copper-v[\d.]+, fingerprint [0-9a-f]{12} ", sections["The AI call"])
    assert "Every figure in the reply matched" in sections["Checks"]
    assert "Buy 2 AAPL (about $380.00): declined by you" in sections["Order cards"]
    assert "Copper changed nothing by itself" in sections["What changed"]
    assert body["data"]["portfolio"]["cash"] == 10000.0


def test_details_explain_a_fallback(client):
    turn = say(client, "Buy 1 TSLA").json()["turn"]
    sections = client.get(f"/api/copper/turns/{turn['id']}/details").json()["sections"]
    call = " ".join(next(s for s in sections if s["title"] == "The AI call")["items"])
    assert "The AI was unavailable (no API key is set)" in call
    assert "scripted assistant answered" in call


@pytest.mark.parametrize("path", ["approve", "decline"])
def test_unknown_card(client, path):
    assert client.post(f"/api/copper/cards/999/{path}").status_code == 404


# --- phase 6: approving limit and stop orders, alerts and cancels ----------------------------


LIMIT_AMZN = {
    "ticker": "AMZN",
    "side": "buy",
    "shares": 2,
    "order_type": "limit",
    "limit_price": 180,
}


def use_model(*answers) -> FakeModel:
    model = FakeModel(*answers)
    app.dependency_overrides[copper_client] = lambda: model.client(ai_settings())
    return model


def test_approving_a_limit_card_places_an_open_order(client):
    use_model(
        reply(
            "Here's a limit card.",
            proposal(ticker="AMZN", size=2, order_type="limit", limit_price=180),
        )
    )
    card = card_of(say(client, "Buy 2 AMZN if it drops to $180"))
    assert (card["order_type"], card["limit_price"], card["estimated_total"]) == (
        "limit",
        180.0,
        360.0,
    )
    assert client.get("/api/orders/open").json()["orders"] == []
    res = client.post(f"/api/copper/cards/{card['id']}/approve").json()
    assert res["card"]["status"] == "approved" and res["orders_changed"] is True
    assert res["message"] == (
        "Limit order placed: buy 2 AMZN at $180.00 or lower. "
        "It waits in Orders & alerts until the price gets there."
    )
    [order] = client.get("/api/orders/open").json()["orders"]
    assert order["id"] == res["card"]["order_id"] and order["limit_price"] == 180.0
    assert portfolio(client)["cash"] == 10000.0  # nothing filled yet


def test_approving_alert_and_cancel_cards(client):
    use_model(reply("Alert card.", proposal("alert", "TSLA", condition="above", alert_price=260)))
    card = card_of(say(client, "Alert me if TSLA goes above $260"))
    assert (card["kind"], card["condition"], card["alert_price"]) == ("alert", "above", 260.0)
    res = client.post(f"/api/copper/cards/{card['id']}/approve").json()
    assert res["message"] == "Alert set: TSLA above $260.00. It triggers once."
    assert [a["ticker"] for a in client.get("/api/alerts").json()["alerts"]] == ["TSLA"]

    order = client.post(
        "/api/orders",
        json=LIMIT_AMZN,
    ).json()["order"]
    use_model(reply("Cancel card.", proposal("cancel", "AMZN", order_id=order["id"])))
    cancel = card_of(say(client, "Cancel my AMZN order"))
    assert cancel["kind"] == "cancel" and cancel["target_order_id"] == order["id"]
    assert len(client.get("/api/orders/open").json()["orders"]) == 1  # not until approved
    res = client.post(f"/api/copper/cards/{cancel['id']}/approve").json()
    assert res["message"] == "Cancelled: buy 2 AMZN at $180.00 or lower."
    assert client.get("/api/orders/open").json()["orders"] == []


def test_a_cancel_card_for_an_order_that_already_went_fails_plainly(client):
    order = client.post(
        "/api/orders",
        json=LIMIT_AMZN,
    ).json()["order"]
    use_model(reply("Cancel card.", proposal("cancel", "AMZN", order_id=order["id"])))
    cancel = card_of(say(client, "Cancel my AMZN order"))
    client.delete(f"/api/orders/{order['id']}")  # cancelled by hand first
    res = client.post(f"/api/copper/cards/{cancel['id']}/approve").json()
    assert res["card"]["status"] == "failed"
    assert "already cancelled" in res["card"]["reason"]


def test_details_describe_the_new_cards(client):
    use_model(
        reply(
            "Cards.",
            proposal(ticker="AMZN", size=2, order_type="limit", limit_price=180),
            proposal("alert", "TSLA", condition="above", alert_price=260),
        )
    )
    turn = say(client, "Limit and alert").json()["turn"]
    sections = client.get(f"/api/copper/turns/{turn['id']}/details").json()["sections"]
    cards = " ".join(next(s for s in sections if s["title"] == "Order cards")["items"])
    assert "Limit order to buy 2 AMZN at $180.00 or lower: waiting for your approval." in cards
    assert "Alert when TSLA goes above $260.00: waiting for your approval." in cards
    given = " ".join(next(s for s in sections if s["title"] == "What Copper was given")["items"])
    assert "Your open orders (0) and active alerts (0)." in given
    assert "No simulated market events for your tickers today." in given


def test_copper_cant_cancel_another_visitors_order(make_client):
    alice, bob = make_client(), make_client()
    order = alice.post(
        "/api/orders",
        json=LIMIT_AMZN,
    ).json()["order"]
    model = use_model(reply("Cancel card.", proposal("cancel", "AMZN", order_id=order["id"])))
    turn = say(bob, f"Cancel order #{order['id']}").json()["turn"]
    assert turn["cards"] == [] and f"You don't have an open order #{order['id']}" in turn["reply"]
    # Bob's Copper never sees Alice's orders.
    data = model.bodies[0]["messages"][0]["content"]
    assert '"open_orders":[]' in data
    assert len(alice.get("/api/orders/open").json()["orders"]) == 1


def test_the_suggestion_is_stored_on_the_turn_and_sent_with_the_next(client):
    offer = {
        **reply("You could buy 2 AAPL. Want me to set that up?"),
        "suggestion": {"ticker": "AAPL", "side": "buy", "size_by": "shares", "size": 2},
    }
    model = use_model(offer, reply("I've set up a card.", proposal(ticker="AAPL", size=2)))
    say(client, "Should I buy AAPL?")
    card = card_of(say(client, "Yes, do it"))
    assert (card["ticker"], card["quantity"]) == ("AAPL", 2.0)
    system = model.bodies[1]["messages"][0]["content"]
    assert '"last_suggestion":{"ticker":"AAPL","side":"buy","size_by":"shares","size":2}' in system
