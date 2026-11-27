"""Analytics: every figure from the metrics module, on the trade-history fixture and through the
API; trade sources; CSV export; ranges; and privacy per visitor."""

import csv
import io
from decimal import Decimal

import pytest

from app import analytics, metrics
from app.copper_api import copper_client
from app.main import app
from app.metrics import FillRecord
from eval import fixture
from tests.conftest import buy, sell
from tests.fakes import FakeModel, ai_settings, proposal, reply

D = Decimal


@pytest.fixture
def history():
    fx = fixture.build("history")
    yield fx
    fx.close()


# --- the trade-history fixture ---------------------------------------------------------------


def test_figures_on_the_trade_history_fixture(history):
    a = analytics.analytics(history.conn, history.market, history.user_id, "All")
    s = a["stats"]
    assert (s["closed_trades"], s["wins"], s["losses"]) == (3, 1, 2)
    assert s["win_rate_pct"] == 33.33
    assert s["realized_pnl"] == 0.0  # +150 - 50 - 100
    assert s["average_gain"] == 150.0 and s["average_loss"] == -75.0
    assert s["best_trade"]["ticker"] == "MSFT" and s["best_trade"]["realized_pnl"] == 150.0
    assert s["worst_trade"]["ticker"] == "TSLA" and s["worst_trade"]["realized_pnl"] == -100.0
    assert s["max_drawdown_pct"] == 0.0 and s["trades"] == 9
    assert a["pnl"]["realized_pnl"] == 0.0 and a["pnl"]["unrealized_pnl"] == 350.0
    assert a["pnl"]["best_position"]["ticker"] == "NVDA"
    by_ticker = {r["ticker"]: r for r in a["pnl"]["by_ticker"]}
    assert by_ticker["MSFT"] == {
        "ticker": "MSFT",
        "realized_pnl": 150.0,
        "unrealized_pnl": 0.0,
        "total_pnl": 150.0,
        "held": False,
    }
    assert by_ticker["NVDA"]["unrealized_pnl"] == 200.0 and by_ticker["NVDA"]["held"] is True


def test_source_split_you_against_copper(history):
    a = analytics.analytics(history.conn, history.market, history.user_id)
    you, ai = a["you_vs_ai"]["you"], a["you_vs_ai"]["ai"]
    assert (ai["trades"], ai["closed_trades"], ai["realized_pnl"], ai["win_rate_pct"]) == (
        2,
        1,
        150.0,
        100.0,
    )
    assert (you["trades"], you["closed_trades"], you["realized_pnl"], you["win_rate_pct"]) == (
        7,
        2,
        -150.0,
        0.0,
    )
    sources = {(t["ticker"], t["side"]): t["source_label"] for t in a["trades"]}
    assert sources[("MSFT", "buy")] == "Copper (approved)"
    assert sources[("AMZN", "sell")] == "You"


def test_performance_and_allocation_on_the_fixture(history):
    a = analytics.analytics(history.conn, history.market, history.user_id, "All")
    perf = a["performance"]
    assert perf["total_return_pct"] == 3.5  # $10,350 against $10,000
    assert perf["points"][-1]["value"] == 10350.0  # ends at the same total as every screen
    assert perf["benchmark_label"] == "Benchmark: VOO, simulated"
    alloc = a["allocation"]
    assert [x["label"] for x in alloc["by_holding"]] == ["NVDA", "JPM", "AAPL", "Cash"]
    assert alloc["by_holding"][0]["weight_pct"] == 38.65
    sectors = {x["label"]: x["weight_pct"] for x in alloc["by_sector"]}
    assert sectors["Cash"] == 5.31 and "Technology" in sectors
    assert alloc["concentration"]["level"] == "Moderate"  # NVDA at 38.65%
    assert (
        "Low under 25%, Moderate from 25% to 40%, High above 40%" in alloc["concentration"]["rule"]
    )


def test_the_summary_copper_and_the_evaluation_use(history):
    s = history.facts["analytics"]
    assert s["win_rate_pct"] == 33.33 and s["total_realized_pnl"] == 0.0
    assert (s["copper_trades_realized_pnl"], s["your_trades_realized_pnl"]) == (150.0, -150.0)
    # No bare "realized_pnl" at the top level, so no figure can stand in for another.
    assert "realized_pnl" not in s and "you_realized_pnl" not in s and "ai_realized_pnl" not in s
    assert s["return_pct"] == 3.5 and s["max_drawdown_pct"] == 0.0
    assert s["benchmark"] == "VOO (simulated)"
    assert history.facts["analytics_best_trade"] == ["MSFT"]


# --- the metrics behind it ---------------------------------------------------------------------


def test_value_series_replays_fills_against_minute_prices():
    prices = {("AAPL", 0): D("100"), ("AAPL", 60): D("110"), ("AAPL", 120): D("90")}

    def price_at(ticker, minute):
        return prices[(ticker, minute)]

    fills = [FillRecord(10, "AAPL", "buy", D("10"), D("1000"), None)]
    series = metrics.value_series(fills, D("10000"), [0, 60, 120], price_at)
    assert [v for _, v in series] == [D("10000.00"), D("10100.00"), D("9900.00")]
    assert metrics.max_drawdown_pct(v for _, v in series) == D("1.98")  # 10,100 to 9,900


def test_drawdown_takes_the_largest_fall_from_any_peak():
    assert metrics.max_drawdown_pct([100, 120, 90, 130, 117]) == D("25.00")  # 120 -> 90
    assert metrics.max_drawdown_pct([100, 101, 102]) == D("0.00")
    assert metrics.max_drawdown_pct([]) == D("0.00")


def test_trade_stats_with_no_closed_trades():
    s = metrics.trade_stats([])
    assert s["win_rate_pct"] is None and s["average_gain"] is None and s["closed_trades"] == 0
    assert metrics.trades_per_day(0, None, 0) == 0.0
    assert metrics.trades_per_day(6, 0, 3 * 86400) == 2.0
    assert metrics.trades_per_day(5, 0, 3600) == 5.0  # within the first day: all of them


def test_concentration_levels():
    assert [metrics.concentration(w) for w in (0, 24.99, 25, 40, 40.01)] == [
        "Low",
        "Low",
        "Moderate",
        "Moderate",
        "High",
    ]


# --- through the API ---------------------------------------------------------------------------


def test_trade_history_sources_through_the_app(client, market):
    buy(client, "AAPL", shares=1)  # you
    model = FakeModel(reply("Card.", proposal(ticker="MSFT", size=1)))
    app.dependency_overrides[copper_client] = lambda: model.client(ai_settings())
    card = client.post("/api/copper/messages", json={"message": "Buy 1 MSFT"}).json()
    client.post(f"/api/copper/cards/{card['turn']['cards'][0]['id']}/approve")  # Copper approved
    client.post("/api/copper/auto-execute", json={"on": True})
    model.queue.append(reply("Card.", proposal(ticker="JPM", size=1)))
    client.post("/api/copper/messages", json={"message": "Buy 1 JPM"})  # auto-executed
    client.post(
        "/api/orders",
        json={
            "ticker": "AMZN",
            "side": "buy",
            "shares": 1,
            "order_type": "limit",
            "limit_price": 180,
        },
    )
    from app import orders
    from app.db import connect
    from app.settings import get_settings

    market.freeze({"AMZN": 179})
    conn = connect(app.dependency_overrides[get_settings]().db_path)
    orders.process(conn, market)  # the limit order fills
    conn.close()

    body = client.get("/api/analytics").json()
    sources = {t["ticker"]: (t["source"], t["source_label"]) for t in body["trades"]}
    assert sources == {
        "AAPL": ("you", "You"),
        "MSFT": ("copper", "Copper (approved)"),
        "JPM": ("auto", "Copper (auto-executed)"),
        "AMZN": ("order", "Limit or stop order"),
    }
    cards = body["you_vs_ai"]["cards"]
    assert (cards["proposed"], cards["approved_by_you"], cards["auto_executed"]) == (2, 1, 1)
    assert cards["approval_rate_pct"] == 100.0 and cards["decline_rate_pct"] == 0.0
    assert body["you_vs_ai"]["ai"]["trades"] == 2 and body["you_vs_ai"]["you"]["trades"] == 2


def test_ranges(client):
    for key in ("1H", "6H", "1D", "All"):
        body = client.get(f"/api/analytics?range={key}").json()
        assert body["performance"]["range"] == key
        assert len(body["performance"]["points"]) <= analytics.MAX_POINTS
    assert client.get("/api/analytics?range=1Y").status_code == 422


def test_empty_portfolio(client):
    body = client.get("/api/analytics").json()
    assert body["trades"] == [] and body["stats"]["win_rate_pct"] is None
    assert body["performance"]["points"][-1]["value"] == 10000.0
    assert body["allocation"]["by_holding"] == [
        {"label": "Cash", "value": 10000.0, "weight_pct": 100.0}
    ]


def test_csv_export_with_filters(client):
    buy(client, "AAPL", shares=2)
    buy(client, "NVDA", shares=1)
    sell(client, "AAPL", 1)
    res = client.get("/api/analytics/trades.csv")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/csv")
    assert 'attachment; filename="copperline-trades.csv"' in res.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(res.text)))
    assert rows[0] == list(analytics.CSV_COLUMNS)
    assert [(r[1], r[2], r[3], r[4], r[5]) for r in rows[1:]] == [
        ("AAPL", "sell", "1", "190.00", "190.00"),
        ("NVDA", "buy", "1", "800.00", "800.00"),
        ("AAPL", "buy", "2", "190.00", "380.00"),
    ]
    assert rows[1][6] == "0.00" and rows[2][6] == "" and rows[1][7] == "You"
    only = list(
        csv.reader(io.StringIO(client.get("/api/analytics/trades.csv?ticker=AAPL&side=buy").text))
    )
    assert [r[1:3] for r in only[1:]] == [["AAPL", "buy"]]
    assert client.get("/api/analytics/trades.csv?source=robot").status_code == 422


def test_analytics_are_private(make_client):
    alice, bob = make_client(), make_client()
    buy(alice, "AAPL", shares=3)
    sell(alice, "AAPL", 1)
    bob_view = bob.get("/api/analytics").json()
    assert bob_view["trades"] == [] and bob_view["stats"]["closed_trades"] == 0
    assert bob_view["performance"]["total_value"] == 10000.0
    assert bob.get("/api/analytics/trades.csv").text.strip() == ",".join(analytics.CSV_COLUMNS)
    assert len(alice.get("/api/analytics").json()["trades"]) == 2


def test_reset_starts_the_history_afresh(client):
    buy(client, "AAPL", shares=1)
    client.post("/api/portfolio/reset", json={"confirm": True})
    body = client.get("/api/analytics?range=All").json()
    assert body["trades"] == [] and body["performance"]["total_return_pct"] == 0.0


def test_copper_is_given_the_analytics_summary(history):
    from tests.test_copper_ai import ask

    model = FakeModel(reply("Your win rate is 33.33%."))
    result = ask(history, model, "What's my win rate?")
    data = result.context["analytics"]
    assert data["win_rate_pct"] == 33.33 and data["best_trade"]["ticker"] == "MSFT"
    assert result.withheld == []
    system = model.bodies[0]["messages"][0]["content"]
    assert "ANALYTICS (DATA.analytics" in system
