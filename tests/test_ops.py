"""The owner's Operations view: 404 without a passcode, limited tries, a 2-hour session, and
totals only (never any visitor's portfolio)."""

import json
import time

import pytest

from app import ops
from app.copper_api import copper_client
from app.main import app
from tests.conftest import buy
from tests.fakes import FakeModel, ai_settings


def login(client, passcode):
    return client.post("/api/ops/login", json={"passcode": passcode})


@pytest.mark.parametrize(
    "method, path",
    [
        ("get", "/ops"),
        ("post", "/api/ops/login"),
        ("get", "/api/ops/summary"),
        ("post", "/api/ops/logout"),
    ],
)
def test_off_without_a_passcode(client, method, path):
    kwargs = {"json": {"passcode": ""}} if path.endswith("login") else {}
    assert getattr(client, method)(path, **kwargs).status_code == 404


def test_page_and_login(make_client):
    client = make_client(ops_passcode="copper-owner-passcode")
    page = client.get("/ops")
    assert page.status_code == 200 and "Enter the passcode" in page.text
    assert client.get("/api/ops/summary").status_code == 401  # no session yet
    res = login(client, "copper-owner-passcode")
    assert res.status_code == 200
    cookie = res.headers["set-cookie"]
    assert cookie.startswith(f"{ops.COOKIE}=") and "HttpOnly" in cookie
    assert "Max-Age=7200" in cookie and "SameSite=strict" in cookie
    assert client.get("/api/ops/summary").status_code == 200
    client.post("/api/ops/logout")
    assert client.get("/api/ops/summary").status_code == 401


def test_wrong_passcode_is_limited_to_five_tries(make_client):
    client = make_client(ops_passcode="copper-owner-passcode")
    for left in (4, 3, 2, 1, 0):
        res = login(client, "guess")
        assert res.status_code == 401 and f"{left} tries left" in res.json()["error"]
    blocked = login(client, "copper-owner-passcode")  # even the right one, for the hour
    assert blocked.status_code == 429
    assert client.get("/api/ops/summary").status_code == 401


def test_an_expired_or_forged_session_is_refused(make_client):
    client = make_client(ops_passcode="copper-owner-passcode")
    from app.main import app
    from app.settings import get_settings

    settings = app.dependency_overrides[get_settings]()
    past = int(time.time()) - 10
    client.cookies.set(ops.COOKIE, f"{past}.{ops._sign(past, settings)}")
    assert client.get("/api/ops/summary").status_code == 401
    future = int(time.time()) + 3600
    client.cookies.set(ops.COOKIE, f"{future}.{'0' * 64}")
    assert client.get("/api/ops/summary").status_code == 401


def test_totals_only(make_client, copper_model):
    alice, bob = make_client(ops_passcode="copper-owner-passcode"), make_client()
    buy(alice, "AAPL", shares=2)
    buy(bob, "NVDA", shares=1)
    bob.post("/api/copper/messages", json={"message": "Buy 1 TSLA"})
    owner = make_client(ops_passcode="copper-owner-passcode")
    login(owner, "copper-owner-passcode")
    body = owner.get("/api/ops/summary").json()
    assert body["totals_only"] is True
    assert body["visitors"]["total"] == 2  # the owner's page creates no visitor
    assert body["trades"]["total"] == 2 and body["copper_messages"]["total"] == 1
    assert body["cards"]["proposed"] == 1
    assert body["ai_health"]["replies"] == 1 and body["ai_health"]["failed_calls"] == 0
    assert body["cost"]["monthly_cap_usd"] == 5.0
    assert len(body["cost"]["last_7_days"]) == 7
    # Nothing that identifies a visitor or a portfolio.
    text = json.dumps(body)
    for user in (alice, bob):
        user_id = user.cookies["copperline_guest"].rpartition(".")[0]
        assert user_id not in text
    for secret in ("AAPL", "NVDA", "TSLA", "positions", "cash", "watchlist", "user_id"):
        assert secret not in text, secret


def test_limits_reached_are_counted(make_client):
    client = make_client(ops_passcode="copper-owner-passcode", trades_per_hour=1)
    buy(client, "F", shares=1)
    assert buy(client, "F", shares=1).status_code == 429
    login(client, "copper-owner-passcode")
    assert client.get("/api/ops/summary").json()["limits_reached"]["trades"] == 1


def test_cost_against_the_monthly_cap(make_client, copper_model):
    client = make_client(ops_passcode="copper-owner-passcode", openrouter_monthly_cap=3)
    client.post("/api/copper/messages", json={"message": "hello"})
    login(client, "copper-owner-passcode")
    cost = client.get("/api/ops/summary").json()["cost"]
    assert cost["monthly_cap_usd"] == 3.0
    assert cost["month_to_date_usd"] == pytest.approx(0.0004, abs=1e-4)  # the fake model's cost
    assert cost["last_7_days"][-1]["cost_usd"] == pytest.approx(0.0004, abs=1e-4)
    assert cost["month_to_date_pct_of_cap"] == pytest.approx(0.01, abs=0.01)


def test_owner_sees_their_own_address_as_the_limits_count_it(make_client):
    """For checking TRUSTED_PROXIES behind a host: only the owner's own address is shown."""
    client = make_client(ops_passcode="copper-owner-passcode")
    login(client, "copper-owner-passcode")
    you = client.get("/api/ops/summary", headers={"X-Forwarded-For": "198.51.100.7"}).json()["you"]
    # No trusted proxies: the forged header is ignored, and the counted address is the peer's.
    assert you == {
        "address_counted": "testclient",
        "connected_from": "testclient",
        "forwarded_header_used": False,
        "trusted_proxies": "(none)",
    }


def test_cost_counts_copperline_support_too(make_client):
    """The estimate covers both agents, the same calls the daily AI budget counts."""
    client = make_client(ops_passcode="copper-owner-passcode")
    model = FakeModel({"reply": "Open Orders & alerts and choose Add alert.", "actions": []})
    app.dependency_overrides[copper_client] = lambda: model.client(ai_settings())
    assert client.post("/api/support/messages", json={"message": "How?"}).status_code == 200
    login(client, "copper-owner-passcode")
    cost = client.get("/api/ops/summary").json()["cost"]
    assert cost["month_to_date_usd"] == pytest.approx(0.0004, abs=1e-4)
    assert cost["last_7_days"][-1]["cost_usd"] == pytest.approx(0.0004, abs=1e-4)
