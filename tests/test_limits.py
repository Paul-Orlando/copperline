"""Demo limits for the public site: per-visitor message and trade limits, the shared per-address
limit, the daily AI budget (demo-saver mode), what's left, and forwarded headers."""

import pytest
from starlette.requests import Request

from app import limits
from app.sessions import client_address
from app.settings import Settings
from tests.conftest import buy
from tests.fakes import FakeModel, ai_settings


def copper(client, message="hello"):
    return client.post("/api/copper/messages", json={"message": message})


def support(client, message="hello"):
    return client.post("/api/support/messages", json={"message": message})


# --- defaults ------------------------------------------------------------------------------------


def test_public_demo_defaults():
    s = Settings(_env_file=None)
    assert (s.copper_messages_per_hour, s.support_messages_per_hour) == (10, 10)
    assert (s.trades_per_hour, s.ai_messages_per_address_per_hour) == (40, 30)
    assert s.daily_ai_budget_usd == 0.50 and s.trusted_proxies == ""


# --- what's left ---------------------------------------------------------------------------


def test_limits_endpoint_shows_what_is_left(make_client, copper_model):
    client = make_client(copper_messages_per_hour=4, trades_per_hour=5)
    copper(client)
    buy(client, "F", shares=1)
    body = client.get("/api/limits").json()
    assert (body["copper_left"], body["copper_per_hour"]) == (3, 4)
    assert body["support_left"] == 10 and body["trades_left"] == 4
    assert body["saver_mode"] is False and body["close_to_limit"] == 3


def test_order_responses_say_how_many_trades_are_left(make_client):
    client = make_client(trades_per_hour=2)
    assert buy(client, "F", shares=1).json()["trades_left"] == 1
    assert buy(client, "F", shares=1).json()["trades_left"] == 0
    res = buy(client, "F", shares=1)
    assert res.status_code == 429 and "limit of 2 trades an hour" in res.json()["error"]


def test_copper_panel_reports_remaining_messages(make_client, copper_model):
    client = make_client(copper_messages_per_hour=3)
    assert client.get("/api/copper").json()["limits"]["remaining"] == 3
    assert copper(client).json()["limits"]["remaining"] == 2


# --- the daily AI budget -----------------------------------------------------------------------


def test_the_budget_switches_copper_to_demo_saver_mode(make_client, copper_model):
    # The fake model reports $0.00042 per call; a $0.0004 budget is used up after one reply.
    client = make_client(daily_ai_budget_usd=0.0004)
    first = copper(client, "Buy 2 AAPL").json()["turn"]
    assert first["fallback"] is False and len(copper_model.requests) == 1
    second = copper(client, "Buy 2 AAPL").json()
    turn = second["turn"]
    assert turn["fallback"] is True and len(copper_model.requests) == 1  # no AI call
    assert turn["reply"].startswith(limits.SAVER_COPPER)
    assert turn["cards"][0]["ticker"] == "AAPL"  # simple requests still work
    assert second["limits"]["saver_mode"] is True
    details = client.get(f"/api/copper/turns/{turn['id']}/details").json()
    call = " ".join(next(s for s in details["sections"] if s["title"] == "The AI call")["items"])
    assert "daily AI budget" in call


def test_the_budget_switches_support_too(make_client, copper_model):
    client = make_client(daily_ai_budget_usd=0.0004)
    copper(client)  # spends the budget
    turn = support(client, "How do I reset my portfolio?").json()["turn"]
    assert turn["fallback"] is True and turn["reply"].startswith(limits.SAVER_SUPPORT)
    status = client.get("/api/support/status").json()
    assert status["copper"]["status"] == "degraded" and "Demo-saver" in status["copper"]["detail"]


def test_a_zero_budget_means_no_budget(make_client, copper_model):
    client = make_client(daily_ai_budget_usd=0)
    for _ in range(3):
        assert copper(client).json()["turn"]["fallback"] is False


def test_spend_counts_both_agents_and_only_today(make_client, copper_model):
    from app.db import connect
    from app.main import app
    from app.settings import get_settings

    client = make_client()
    copper(client)
    support(client)
    conn = connect(app.dependency_overrides[get_settings]().db_path)
    try:
        assert limits.todays_ai_spend(conn) == pytest.approx(0.00084)
        conn.execute("UPDATE copper_turns SET created_at = '2020-01-01T00:00:00.000000Z'")
        assert limits.todays_ai_spend(conn) == pytest.approx(0.00042)
    finally:
        conn.close()


def test_operations_view_shows_todays_spend_against_the_budget(make_client, copper_model):
    client = make_client(ops_passcode="copper-owner-passcode", daily_ai_budget_usd=0.25)
    copper(client)
    client.post("/api/ops/login", json={"passcode": "copper-owner-passcode"})
    today = client.get("/api/ops/summary").json()["today"]
    assert today["daily_budget_usd"] == 0.25 and today["saver_mode"] is False
    assert today["ai_spend_usd"] == pytest.approx(0.00042)


# --- forwarded headers ---------------------------------------------------------------------


def request_from(peer: str, forwarded: str | None = None) -> Request:
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded else []
    return Request({"type": "http", "client": (peer, 1234), "headers": headers})


def test_forwarded_headers_are_ignored_by_default():
    settings = Settings(_env_file=None)
    assert client_address(request_from("203.0.113.9", "198.51.100.1"), settings) == "203.0.113.9"


def test_forwarded_headers_are_read_only_from_trusted_proxies():
    settings = Settings(_env_file=None, trusted_proxies="10.0.0.0/8, 100.64.0.0/10")
    # From the trusted proxy: the visitor is the first untrusted hop from the right.
    assert client_address(request_from("10.1.2.3", "198.51.100.7"), settings) == "198.51.100.7"
    forged = request_from("10.1.2.3", "1.2.3.4, 198.51.100.7, 100.64.0.9")
    assert client_address(forged, settings) == "198.51.100.7"  # a faked left-hand entry is ignored
    # Straight from the internet: the header is ignored, however it's set.
    assert client_address(request_from("198.51.100.7", "10.9.9.9"), settings) == "198.51.100.7"


def test_a_forged_header_cant_dodge_the_address_limit(make_client, copper_model):
    """Over HTTP: without trusted proxies, rotating X-Forwarded-For doesn't change the address."""
    visitors = [make_client(ai_messages_per_address_per_hour=2) for _ in range(3)]
    codes = [
        v.post(
            "/api/copper/messages",
            json={"message": "hi"},
            headers={"X-Forwarded-For": f"198.51.100.{i}"},
        ).status_code
        for i, v in enumerate(visitors)
    ]
    assert codes == [200, 200, 429]


def test_fake_model_cost_is_what_the_budget_tests_assume():
    model = FakeModel({"reply": "x", "proposals": []})
    reply = model.client(ai_settings()).complete_json(
        [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}],
        {"type": "object"},
        "t",
        lambda d: d,
    )
    assert reply.calls[-1].cost_usd == pytest.approx(0.00042)
