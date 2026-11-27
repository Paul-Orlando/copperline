import sqlite3

from app.sessions import COOKIE_NAME
from tests.conftest import buy, sell


def test_new_visitor_gets_cash_and_default_watchlist(client):
    res = client.get("/api/portfolio")
    assert res.status_code == 200
    body = res.json()
    assert body["cash"] == 10000.0
    assert body["positions"] == []
    tickers = [w["ticker"] for w in client.get("/api/watchlist").json()["watchlist"]]
    assert len(tickers) == 10
    assert "AAPL" in tickers and "NFLX" in tickers and "PYPL" not in tickers


def test_cookie_is_signed_and_http_only(client):
    res = client.get("/api/portfolio")
    header = res.headers["set-cookie"]
    assert header.startswith(f"{COOKIE_NAME}=")
    assert "HttpOnly" in header
    assert "samesite=lax" in header.lower()
    user_id, _, mac = client.cookies[COOKIE_NAME].rpartition(".")
    assert user_id and len(mac) == 64


def test_same_visitor_keeps_portfolio(client):
    buy(client, "AAPL", shares=1)
    res = client.get("/api/portfolio")
    assert "set-cookie" not in res.headers
    assert [p["ticker"] for p in res.json()["positions"]] == ["AAPL"]


def test_two_visitors_never_see_each_others_portfolio(make_client):
    alice, bob = make_client(), make_client()
    assert buy(alice, "AAPL", shares=5).status_code == 200
    assert alice.cookies[COOKIE_NAME] != bob.cookies.get(COOKIE_NAME)

    bob_view = bob.get("/api/portfolio").json()
    assert bob_view["cash"] == 10000.0
    assert bob_view["positions"] == []
    assert alice.get("/api/portfolio").json()["cash"] == 10000.0 - 950.0


def test_visitor_cannot_sell_another_visitors_shares(make_client):
    alice, bob = make_client(), make_client()
    buy(alice, "NVDA", shares=2)
    bob.get("/api/portfolio")
    res = sell(bob, "NVDA", 1)
    assert res.status_code == 400
    assert "don't hold any NVDA" in res.json()["error"]
    nvda = alice.get("/api/portfolio").json()["positions"][0]
    assert nvda["ticker"] == "NVDA" and nvda["quantity"] == 2.0


def test_orders_belong_to_their_visitor(make_client, tmp_path):
    alice, bob = make_client(), make_client()
    buy(alice, "AAPL", shares=1)
    buy(bob, "MSFT", shares=1)
    with sqlite3.connect(tmp_path / "test.db") as conn:
        rows = conn.execute("SELECT user_id, ticker FROM orders").fetchall()
    owners = {ticker: user for user, ticker in rows}
    assert owners["AAPL"] != owners["MSFT"]


def test_watchlists_are_separate(make_client):
    alice, bob = make_client(), make_client()
    alice.post("/api/watchlist", json={"ticker": "PYPL"})
    alice.delete("/api/watchlist/NFLX")
    bob_list = [w["ticker"] for w in bob.get("/api/watchlist").json()["watchlist"]]
    assert "PYPL" not in bob_list and "NFLX" in bob_list


def test_tampered_cookie_gets_a_new_guest(make_client):
    alice = make_client()
    buy(alice, "AAPL", shares=1)
    user_id = alice.cookies[COOKIE_NAME].rpartition(".")[0]

    mallory = make_client()
    mallory.cookies.set(COOKIE_NAME, f"{user_id}.{'0' * 64}")
    res = mallory.get("/api/portfolio")
    assert res.json()["positions"] == []
    # A fresh guest cookie is issued for a different user.
    assert res.cookies[COOKIE_NAME].rpartition(".")[0] != user_id


def test_cookie_signed_with_another_secret_is_refused(make_client):
    alice = make_client(session_secret="secret-one")
    buy(alice, "AAPL", shares=1)
    other = make_client(session_secret="secret-two")
    other.cookies.set(COOKIE_NAME, alice.cookies[COOKIE_NAME])
    assert other.get("/api/portfolio").json()["positions"] == []


def test_first_request_that_fails_still_sets_cookie(client):
    res = client.post("/api/watchlist", json={"ticker": "ZZZZZ"})
    assert res.status_code == 400
    assert COOKIE_NAME in res.headers.get("set-cookie", "")


def test_every_table_has_user_id(client, tmp_path):
    client.get("/api/portfolio")
    with sqlite3.connect(tmp_path / "test.db") as conn:
        tables = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        for table in tables:
            columns = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
            if table in COUNT_ONLY_TABLES:
                # Owner-only counters: no visitor, no portfolio, only what's needed to count.
                assert set(columns) == COUNT_ONLY_TABLES[table], table
                continue
            assert "user_id" in columns, table
    assert set(tables) >= {"users", "positions", "orders", "watchlist"}
    assert set(COUNT_ONLY_TABLES) <= set(tables)


# Tables for the Operations view's totals that hold no visitor data at all (phase 8): which
# limit was reached and when, and passcode tries per keyed hash of an address.
COUNT_ONLY_TABLES = {
    "limit_hits": {"id", "kind", "created_at"},
    "ops_attempts": {"id", "address", "created_at"},
}


def test_reset_clears_only_that_visitor(make_client):
    alice, bob = make_client(), make_client()
    buy(alice, "AAPL", shares=3)
    alice.post("/api/watchlist", json={"ticker": "PYPL"})
    buy(bob, "MSFT", shares=2)
    bob.post("/api/watchlist", json={"ticker": "DIS"})

    res = alice.post("/api/portfolio/reset", json={"confirm": True})
    assert res.status_code == 200
    assert res.json()["cash"] == 10000.0 and res.json()["positions"] == []
    alice_list = [w["ticker"] for w in alice.get("/api/watchlist").json()["watchlist"]]
    assert "PYPL" not in alice_list and len(alice_list) == 10

    bob_view = bob.get("/api/portfolio").json()
    assert bob_view["cash"] == 10000.0 - 840.0
    assert [p["ticker"] for p in bob_view["positions"]] == ["MSFT"]
    assert "DIS" in [w["ticker"] for w in bob.get("/api/watchlist").json()["watchlist"]]


def test_reset_needs_confirm(client):
    buy(client, "AAPL", shares=1)
    for body in ({}, {"confirm": False}):
        res = client.post("/api/portfolio/reset", json=body)
        assert res.status_code == 400
        assert "confirm" in res.json()["error"]
    assert len(client.get("/api/portfolio").json()["positions"]) == 1
