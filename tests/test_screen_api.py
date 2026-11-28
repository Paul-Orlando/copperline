import sqlite3
from decimal import Decimal

from app import metrics
from app.db import connect
from app.metrics import Holdings, Position
from app.tickers import TICKERS
from tests.conftest import buy

D = Decimal


def test_every_ticker_has_a_company_name():
    for t in TICKERS.values():
        assert t.name and t.name != t.symbol
    assert TICKERS["AAPL"].name == "Apple Inc."


def test_names_in_prices_and_watchlist(client):
    prices = {p["ticker"]: p for p in client.get("/api/prices").json()["prices"]}
    assert prices["AAPL"]["name"] == "Apple Inc."
    watch = client.get("/api/watchlist").json()["watchlist"]
    assert all(w["name"] for w in watch)


def test_price_payload_has_server_time(client):
    body = client.get("/api/prices").json()
    assert isinstance(body["time"], int) and body["time"] > 1_700_000_000


def test_history_endpoint(client):
    body = client.get("/api/history?tickers=AAPL,msft").json()
    assert body["label"] == "SIM"
    assert len(body["history"]["AAPL"]) == 1440
    assert body["history"]["AAPL"][-1]["value"] == 190.0
    thin = client.get("/api/history?tickers=AAPL&points=48").json()["history"]["AAPL"]
    assert len(thin) == 48
    assert thin[-1] == body["history"]["AAPL"][-1]


def test_history_refuses_unknown_tickers(client):
    res = client.get("/api/history?tickers=AAPL,ZZZZZ")
    assert res.status_code == 400
    assert "ZZZZZ isn't available" in res.json()["error"]


def test_preview_shows_cost_and_risk_without_trading(client):
    res = client.post("/api/orders/preview", json={"ticker": "AMZN", "side": "buy", "amount": 200})
    body = res.json()
    assert body["ok"] is True
    assert body["quantity"] == 1.0811 and body["estimated_total"] == 200.0
    too_much = client.post(
        "/api/orders/preview", json={"ticker": "AAPL", "side": "buy", "shares": 1000}
    ).json()
    assert too_much["ok"] is False and too_much["reason"].startswith("Not enough cash")
    unknown = client.post(
        "/api/orders/preview", json={"ticker": "ZZZZZ", "side": "buy", "shares": 1}
    ).json()
    assert unknown == {"ok": False, "reason": unknown["reason"]}
    portfolio = client.get("/api/portfolio").json()
    assert portfolio["cash"] == 10000.0 and portfolio["positions"] == []
    assert client.get("/api/orders").json()["orders"] == []


def test_orders_lists_this_visitors_fills(make_client):
    alice, bob = make_client(), make_client()
    buy(alice, "AAPL", shares=1)
    buy(alice, "ZZZZZ", shares=1)  # rejected: not a fill
    buy(bob, "MSFT", shares=1)
    orders = alice.get("/api/orders").json()["orders"]
    assert [(o["ticker"], o["side"], o["quantity"], o["total"]) for o in orders] == [
        ("AAPL", "buy", 1.0, 190.0)
    ]


def test_first_visit_notice_is_remembered_per_visitor(make_client):
    alice, bob = make_client(), make_client()
    assert alice.get("/api/me").json() == {"acknowledged": False}
    assert alice.post("/api/me/acknowledge").json() == {"acknowledged": True}
    assert alice.get("/api/me").json() == {"acknowledged": True}
    assert bob.get("/api/me").json() == {"acknowledged": False}


def test_day_change_from_opening_prices():
    h = Holdings(cash=D("100"), positions=(Position("AAPL", D("10"), D("180")),))
    m = metrics.compute(h, {"AAPL": D("190")}, {"AAPL": D("188")})
    assert m.day_change == D("20.00")  # 10 shares x ($190 - $188)
    assert m.day_change_pct == D("1.01")  # $20 on $1,980 at the open
    assert m.position("AAPL").day_change == D("20.00")
    assert metrics.compute(h, {"AAPL": D("190")}).day_change == D("0.00")


def test_day_change_counts_shares_bought_today_from_their_purchase_price():
    """As brokers count it: shares held at the open count from the open; shares bought today
    from their purchase price; shares sold today up to their sale price."""
    opens, prices = {"AAPL": D("188"), "NVDA": D("820")}, {"AAPL": D("190"), "NVDA": D("800")}
    # All 10 AAPL bought today at $189.90: +$1.00, not 10 x ($190 - $188) = +$20.
    bought = Holdings(cash=D("100"), positions=(Position("AAPL", D("10"), D("189.90")),))
    today = {"AAPL": metrics.TodaysTrades(shares=D("10"), cash=D("1899"))}
    m = metrics.compute(bought, prices, opens, today)
    assert m.day_change == D("1.00") and m.position("AAPL").day_change == D("1.00")
    # 10 held at the open, 5 more bought today at $191: 10 x $2 + 5 x -$1 = +$15.
    mixed = Holdings(cash=D("100"), positions=(Position("AAPL", D("15"), D("185")),))
    today = {"AAPL": metrics.TodaysTrades(shares=D("5"), cash=D("955"))}
    assert metrics.compute(mixed, prices, opens, today).day_change == D("15.00")
    # 5 NVDA held at the open ($820), all sold today at $810: -$50, though none is held now.
    cash_only = Holdings(cash=D("4150"))
    today = {"NVDA": metrics.TodaysTrades(shares=D("-5"), cash=D("-4050"))}
    m = metrics.compute(cash_only, prices, opens, today)
    assert m.day_change == D("-50.00")
    # No trades today: unchanged from the opening-price rule.
    held = Holdings(cash=D("100"), positions=(Position("AAPL", D("10"), D("180")),))
    assert metrics.compute(held, prices, opens, {}).day_change == D("20.00")


def test_a_new_visitor_who_buys_today_sees_day_change_from_the_purchase(client, market):
    """Through the app: a visitor who just bought sees today's change from their purchase, even
    after the price had already fallen from the open before they bought."""
    market.freeze({"MSFT": 400})
    opens = market.opens()
    assert opens["MSFT"] != D("400")  # the day opened elsewhere
    buy(client, "MSFT", shares=2)  # 2 x $400
    market.freeze({"MSFT": 401})
    body = client.get("/api/portfolio").json()
    assert body["day_change"] == 2.0  # 2 x ($401 - $400), not 2 x ($401 - open)
    assert body["positions"][0]["day_change"] == 2.0


def test_portfolio_includes_day_change(client):
    body = client.get("/api/portfolio").json()
    assert body["day_change"] == 0.0 and "day_change_pct" in body


def test_old_database_gets_the_new_column(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as old:
        old.execute("CREATE TABLE users (user_id TEXT PRIMARY KEY, cash REAL, created_at TEXT)")
        old.execute("INSERT INTO users VALUES ('u1', 10000, 'then')")
    conn = connect(str(path))
    columns = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
    assert "acknowledged_at" in columns
    assert conn.execute("SELECT cash FROM users WHERE user_id = 'u1'").fetchone()[0] == 10000
    conn.close()
