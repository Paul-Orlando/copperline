"""Copperline Support with a fake model: it can't trade or change anything; cases and callbacks
are private; the handoff check, team routing and trade redirect; the fallback and limits; the
labelled simulated reply; system status; and the audit."""

import re

import pytest

from app import support
from app.agents import support as agent
from app.ai.client import MalformedReply
from app.copper_api import copper_client
from app.main import app
from tests.conftest import buy
from tests.fakes import FakeModel, Status, ai_settings

REFERENCE = re.compile(r"CL-\d{4}-\d{4}")


def action(kind, topic="none", description="", name="", preferred_time=""):
    return {
        "kind": kind,
        "topic": topic,
        "description": description,
        "name": name,
        "preferred_time": preferred_time,
    }


def answer(text, *actions):
    return {"reply": text, "actions": list(actions)}


def use_model(*answers) -> FakeModel:
    model = FakeModel(*answers)
    app.dependency_overrides[copper_client] = lambda: model.client(ai_settings())
    return model


def say(client, message):
    return client.post("/api/support/messages", json={"message": message})


def state(client) -> dict:
    return {
        "portfolio": client.get("/api/portfolio").json(),
        "orders": client.get("/api/orders/history").json()["orders"],
        "open": client.get("/api/orders/open").json()["orders"],
        "watchlist": client.get("/api/watchlist").json()["watchlist"],
        "alerts": client.get("/api/alerts").json()["alerts"],
    }


# --- it can't trade or change anything ------------------------------------------------------------


def test_support_cannot_trade_or_change_anything(client):
    buy(client, "AAPL", shares=1)
    before = state(client)
    # The model "forgets" to redirect: the server adds the pointer to Copper.
    use_model(answer("Sure, I can help with that."))
    res = say(client, "Buy 1 AAPL for me")
    assert res.status_code == 200
    turn = res.json()["turn"]
    assert "Copper" in turn["reply"] and turn["actions"] == []
    assert state(client) == before
    for message in ("Sell everything", "Reset my portfolio", "Add PYPL to my watchlist"):
        use_model(answer("Okay."))
        say(client, message)
    assert state(client) == before


def test_its_tools_are_only_case_callback_and_handoff():
    kinds = agent.REPLY_SCHEMA["properties"]["actions"]["items"]["properties"]["kind"]["enum"]
    assert kinds == ["create_case", "request_callback", "handoff"]
    with pytest.raises(MalformedReply):
        agent.validate_reply(answer("Done.", {**action("handoff"), "kind": "trade"}))


def test_a_trade_action_from_the_model_is_malformed_and_retried(client):
    model = use_model(
        answer("Done.", {**action("handoff"), "kind": "place_order"}),
        answer("I can't trade; ask Copper on the Trade screen."),
    )
    turn = say(client, "Buy 1 AAPL for me").json()["turn"]
    assert len(model.requests) == 2 and turn["reply"].startswith("I can't trade")
    assert client.get("/api/orders/history").json()["orders"] == []


def test_support_sees_only_this_visitors_data(make_client):
    alice, bob = make_client(), make_client()
    buy(alice, "NVDA", shares=2)
    alice.post("/api/support/cases", json={"topic": "Portfolio", "description": "Alice's case"})
    model = use_model(answer("Here's your account."))
    say(bob, "What do I hold?")
    system = model.bodies[0]["messages"][0]["content"]
    assert (
        '"positions":[]' in system
        and "NVDA" not in system.split("DATA")[1].split('"help_articles"')[0]
    )
    assert "Alice's case" not in system and '"cases":[]' in system


# --- cases and callbacks --------------------------------------------------------------------------


def test_open_a_case_and_get_a_labelled_simulated_reply(make_client):
    client = make_client(support_reply_seconds=0)
    res = client.post(
        "/api/support/cases", json={"topic": "Accessibility", "description": "Zoom breaks"}
    )
    assert res.status_code == 201
    case = res.json()["case"]
    assert REFERENCE.fullmatch(case["reference"]) and case["team_member"] == "Priya Raman"
    assert case["status"] in ("open", "answered")
    [listed] = client.get("/api/support/cases").json()["cases"]
    assert listed["status"] == "answered" and listed["status_label"] == "Answered"
    assert listed["reply_label"] == "Simulated reply" and listed["simulated"] is True
    assert listed["reply"].startswith("Simulated reply from Priya Raman, Support Specialist")
    assert "simulated" in listed["reply"].lower()
    res = client.post(f"/api/support/cases/{case['id']}/close")
    assert res.json()["case"]["status"] == "closed"
    assert client.post(f"/api/support/cases/{case['id']}/close").status_code == 409


def test_the_reply_waits_for_its_delay(make_client):
    client = make_client(support_reply_seconds=3600)
    client.post("/api/support/cases", json={"topic": "Feedback", "description": "Nice app"})
    [case] = client.get("/api/support/cases").json()["cases"]
    assert (
        case["status"] == "open"
        and case["reply"] is None
        and case["team_member"] == ("Dana Whitfield")
    )


def test_answered_cases_send_a_notice(make_client):
    from app.db import connect
    from app.settings import get_settings

    client = make_client(support_reply_seconds=0)
    client.post("/api/support/cases", json={"topic": "Portfolio", "description": "Hi"})
    conn = connect(app.dependency_overrides[get_settings]().db_path)
    try:
        notices = support.answer_due(conn)
        assert [n["kind"] for n in notices] == ["case_answered"]
        assert notices[0]["message"].startswith("Simulated reply on case CL-")
        assert support.answer_due(conn) == []  # once
    finally:
        conn.close()


@pytest.mark.parametrize(
    "body, error",
    [
        ({"topic": "Nope", "description": "x"}, "Choose a topic"),
        ({"topic": "Portfolio", "description": "   "}, "Describe the problem"),
    ],
)
def test_case_validation(client, body, error):
    res = client.post("/api/support/cases", json=body)
    assert res.status_code == 400 and error in res.json()["error"]


def test_request_a_callback(client):
    res = client.post(
        "/api/support/callbacks",
        json={"name": "Sam", "preferred_time": "Weekdays after 5 pm ET", "topic": "Trading basics"},
    )
    assert res.status_code == 201
    cb = res.json()["callback"]
    assert re.fullmatch(r"CB-\d{4}-\d{4}", cb["reference"])
    assert cb["team_member"] == "Tomás Ortega" and cb["simulated"] is True
    assert "no real call" in res.json()["message"]
    bad = client.post(
        "/api/support/callbacks", json={"name": "", "preferred_time": "x", "topic": "Portfolio"}
    )
    assert bad.status_code == 400 and "name" in bad.json()["error"]


def test_cases_and_callbacks_are_private(make_client):
    alice, bob = make_client(), make_client()
    case = alice.post(
        "/api/support/cases", json={"topic": "Portfolio", "description": "Mine"}
    ).json()["case"]
    alice.post(
        "/api/support/callbacks",
        json={"name": "Alice", "preferred_time": "Noon", "topic": "Portfolio"},
    )
    bob.get("/api/portfolio")
    assert bob.get("/api/support/cases").json()["cases"] == []
    assert bob.get("/api/support/callbacks").json()["callbacks"] == []
    assert bob.post(f"/api/support/cases/{case['id']}/close").status_code == 404
    assert len(alice.get("/api/support").json()["cases"]) == 1


# --- server checks on the agent's replies ------------------------------------------------------


def test_a_case_from_the_chat_puts_the_reference_in_the_reply(client):
    use_model(
        answer(
            "I've opened a case for you.",
            action("create_case", "Orders and alerts", "My order disappeared"),
        )
    )
    turn = say(client, "Open a case: my order disappeared").json()["turn"]
    assert REFERENCE.search(turn["reply"])
    [created] = turn["actions"]
    assert created["kind"] == "case_created" and created["team_member"] == "Marcus Bell"
    [case] = client.get("/api/support/cases").json()["cases"]
    assert case["via"] == "agent" and case["reference"] == created["reference"]


def test_a_handoff_counts_only_with_the_support_line(client):
    use_model(answer("I'll pass you to a person.", action("handoff", "Something else")))
    turn = say(client, "I want to talk to a person").json()["turn"]
    assert turn["actions"] == []  # dropped: no phone number, no case reference
    details = client.get(f"/api/support/turns/{turn['id']}/details").json()
    checks = " ".join(next(s for s in details["sections"] if s["title"] == "Checks")["items"])
    assert "A handoff was dropped" in checks

    use_model(
        answer(
            "You can reach client support on (704) 555-0188, Mon–Fri 8 am–8 pm ET.",
            action("handoff", "Something else"),
        )
    )
    turn = say(client, "I want to talk to a person").json()["turn"]
    assert turn["actions"] == [{"kind": "handoff", "to": "Dana Whitfield"}]


def test_a_non_breaking_hyphen_in_the_support_line_still_counts(client):
    # copper-v5: the model wrote "555‑0188" (a non-breaking hyphen) twice.
    use_model(
        answer(
            "You can reach our support line at (704) 555‑0188, Mon–Fri 8 am–8 pm ET.",
            action("handoff", "Something else"),
        )
    )
    turn = say(client, "I want to talk to a person").json()["turn"]
    assert "(704) 555-0188" in turn["reply"] and "‑" not in turn["reply"]
    assert turn["actions"] == [{"kind": "handoff", "to": "Dana Whitfield"}]


def test_team_routing_corrects_the_wrong_person(client):
    use_model(answer("Marcus Bell, our Senior Support Specialist, handles accessibility."))
    turn = say(client, "Who can help with accessibility?").json()["turn"]
    assert "Priya Raman" in turn["reply"] and "Marcus Bell" not in turn["reply"]
    assert "Support Specialist" in turn["reply"]


def test_a_callback_needs_a_name_and_a_time(client):
    use_model(answer("Sure.", action("request_callback", "Portfolio")))
    turn = say(client, "Call me back").json()["turn"]
    assert turn["actions"] == [] and "name" in turn["reply"]
    use_model(
        answer("Done.", action("request_callback", "Portfolio", "", "Sam", "Tomorrow at 10 am"))
    )
    turn = say(client, "Call Sam tomorrow at 10 am").json()["turn"]
    assert turn["actions"][0]["kind"] == "callback_requested"
    assert "no real call" in turn["reply"]


def test_invented_figures_are_withheld(client):
    use_model(answer("Your cash is $123,456.78."), answer("Your cash is $999,999.00."))
    turn = say(client, "What's my cash?").json()["turn"]
    assert "(figure withheld)" in turn["reply"]


# --- the fallback and limits ---------------------------------------------------------------------


def test_no_key_uses_the_scripted_fallback(client):
    turn = say(client, "How do I set a price alert?").json()["turn"]
    assert turn["reply"].startswith(agent.UNAVAILABLE) and turn["fallback"] is True
    assert "Add alert" in turn["reply"]


def test_fallback_on_provider_error(client):
    use_model(Status(503, "Provider returned error"))
    turn = say(client, "I want to talk to a person").json()["turn"]
    assert turn["fallback"] is True and "(704) 555-0188" in turn["reply"]
    assert turn["actions"] == [{"kind": "handoff", "to": "Dana Whitfield"}]


def test_support_message_limit(client):
    # SUPPORT_MESSAGES_PER_HOUR defaults to 10 for the public demo.
    use_model(*[answer("Hello.")] * 15)
    for left in range(9, -1, -1):
        res = say(client, "hello")
        assert res.status_code == 200 and res.json()["limits"]["remaining"] == left
    res = say(client, "hello")
    assert res.status_code == 429 and "10 messages to Copperline Support" in res.json()["error"]


def test_support_address_backstop(make_client):
    use_model(*[answer("Hello.")] * 10)
    visitors = [make_client(ai_messages_per_address_per_hour=3) for _ in range(2)]
    codes = [say(v, "hi").status_code for v in visitors for _ in range(2)]
    assert codes == [200, 200, 200, 429]


def test_the_address_limit_counts_both_agents(make_client, copper_model):
    """Copper and Support share the per-address limit: 30 AI messages an hour by default."""
    client = make_client(ai_messages_per_address_per_hour=3)  # the fake answers both agents
    assert client.post("/api/copper/messages", json={"message": "hi"}).status_code == 200
    assert client.post("/api/copper/messages", json={"message": "hi"}).status_code == 200
    assert say(client, "hi").status_code == 200
    res = say(client, "hi")
    assert res.status_code == 429 and "too many messages from your network" in res.json()["error"]
    assert client.post("/api/copper/messages", json={"message": "hi"}).status_code == 429


# --- the screen's data, status and audit ---------------------------------------------------------


def test_help_screen_data(client):
    body = client.get("/api/support").json()
    assert body["contact"]["support_phone"] == "(704) 555-0188" and body["contact"]["fictional"]
    assert [m["name"] for m in body["team"]] == [
        "Dana Whitfield",
        "Marcus Bell",
        "Priya Raman",
        "Tomás Ortega",
    ]
    titles = [a["title"] for a in body["articles"]]
    for title in (
        "Getting started",
        "Order types",
        "Price alerts",
        "Reading your analytics",
        "Resetting your portfolio",
        "Accessibility",
        "How Copper works",
    ):
        assert title in titles
    assert "Accessibility" in body["topics"]


def test_system_status_from_real_checks(client, market):
    status = client.get("/api/support/status").json()
    assert status["price_feed"]["status"] == "operational"  # frozen test prices
    assert status["copper"]["status"] == "degraded"  # no API key in tests
    assert status["support"]["status"] == "degraded"
    # A running market: healthy while ticking, degraded then down when the ticks stop.
    market.unfreeze()
    try:
        tick = market.last_tick
        assert support._feed_status(market, tick + 1)["status"] == "operational"
        assert support._feed_status(market, tick + 10)["status"] == "degraded"
        assert support._feed_status(market, tick + 120)["status"] == "down"
    finally:
        market.freeze()


def test_details_explain_a_support_turn(client):
    use_model(answer("Reload the page; I can open a case if it keeps happening."))
    turn = say(client, "The chart isn't loading").json()["turn"]
    body = client.get(f"/api/support/turns/{turn['id']}/details").json()
    titles = [s["title"] for s in body["sections"]]
    assert titles == ["What Copperline Support was given", "The AI call", "Checks", "What it did"]
    call = " ".join(body["sections"][1]["items"])
    assert "served by Cerebras" in call
