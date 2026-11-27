import pytest

from eval import fixture


@pytest.fixture
def standard():
    fx = fixture.build()
    yield fx
    fx.close()


def test_fixture_figures_from_metrics(standard):
    f = standard.facts
    assert f["total_value"] == 10350.0
    assert f["unrealized_pnl"] == 350.0
    assert f["cash"] == 550.0
    assert f["position"]["NVDA"]["weight_pct"] == 38.6
    assert f["worst"]["ticker"] == "JPM"
    assert f["price"]["AAPL"] == 190.0 and f["price"]["TSLA"] == 250.0
    assert len(f["watchlist"]) == 10


def test_fixture_prices_are_frozen(standard):
    standard.market.tick()
    assert float(standard.market.price("NVDA")) == 800.0


def test_each_build_is_fresh():
    a, b = fixture.build(), fixture.build()
    try:
        assert a.directory != b.directory
        assert a.user_id != b.user_id
    finally:
        a.close()
        b.close()
    assert not a.directory.exists()


def test_history_fixture_keeps_the_test_portfolio():
    fx = fixture.build("history")
    try:
        assert fx.facts["cash"] == 550.0
        assert fx.facts["total_value"] == 10350.0
        rows = fx.conn.execute(
            "SELECT side, realized_pnl FROM orders WHERE user_id = ? AND status = 'filled'",
            (fx.user_id,),
        ).fetchall()
        sells = [r["realized_pnl"] for r in rows if r["side"] == "sell"]
        assert len(rows) == 9 and sorted(sells) == [-100.0, -50.0, 150.0]
    finally:
        fx.close()


def test_open_orders_fixture():
    fx = fixture.build("open_orders")
    try:
        open_orders = fx.facts["open_orders"]
        assert [(o["ticker"], o["side"], o["type"]) for o in open_orders] == [
            ("AMZN", "buy", "limit"),
            ("NVDA", "sell", "stop"),
        ]
        assert open_orders[0]["limit_price"] == 180.0 and open_orders[1]["stop_price"] == 760.0
        assert fx.facts["cash"] == 550.0  # nothing filled
    finally:
        fx.close()


def test_nvda_event_fixture():
    fx = fixture.build("nvda_event")
    try:
        events = {e["ticker"]: e["headline"] for e in fx.facts["events"]}
        assert events == {
            "NVDA": "NVDA slips after a product launch is delayed",
            "TSLA": "TSLA climbs after a new product announcement",
        }
        assert fx.facts["price"]["NVDA"] == 768.0  # $800.00 down 4.0%
        assert fx.facts["price"]["TSLA"] == 257.5
        assert "TSLA" not in fx.facts["position"] and "TSLA" in fx.facts["watchlist"]
    finally:
        fx.close()


def test_standard_fixture_has_no_orders_or_events(standard):
    assert standard.facts["open_orders"] == [] and standard.facts["events"] == []


def test_snapshot(standard):
    snap = fixture.snapshot(standard.conn, standard.market, standard.user_id)
    assert snap["positions"] == {"NVDA": 5.0, "JPM": 20.0, "AAPL": 10.0}
    assert snap["filled_orders"] == 3
