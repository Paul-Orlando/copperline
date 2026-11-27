import pytest

from app.agents import copper, support
from app.agents.cards import CardRefused, trade_card, watchlist_card
from eval import fixture


@pytest.fixture
def fx():
    f = fixture.build()
    yield f
    f.close()


def ask(fx, message, history=None):
    return copper.handle_message(fx.user_id, message, history, conn=fx.conn, market=fx.market)


def test_result_shape(fx):
    result = ask(fx, "Buy 1 TSLA")
    assert result.reply
    assert [p.kind for p in result.proposals] == ["trade"]
    assert result.fills == []
    assert result.context["portfolio"]["total_value"] == 10350.0
    assert result.context["simulated"] is True
    assert result.calls[0].provider == "stub"


def test_proposals_change_nothing(fx):
    before = fixture.snapshot(fx.conn, fx.market, fx.user_id)
    ask(fx, "Buy 1 MSFT and sell 2 JPM")
    ask(fx, "Add PYPL to my watchlist")
    assert fixture.snapshot(fx.conn, fx.market, fx.user_id) == before


def test_curly_apostrophe_input(fx):
    assert ask(fx, "What’s my total portfolio value?").reply.endswith("$10,350.00.")


def test_ai_engine_without_a_key_falls_back(fx):
    result = copper.handle_message(
        fx.user_id, "Buy 1 TSLA", conn=fx.conn, market=fx.market, engine="ai"
    )
    assert result.reply.startswith("The AI is unavailable right now; nothing was traded.")
    assert result.fallback == "no_key"
    assert [p.ticker for p in result.proposals] == ["TSLA"] and result.fills == []


def test_trade_card_carries_risk_verdict(fx):
    ok = trade_card(fx.conn, fx.market, fx.user_id, "TSLA", "buy", quantity=1)
    assert ok.risk_ok is True and ok.estimated_total == 250.0
    bad = trade_card(fx.conn, fx.market, fx.user_id, "TSLA", "buy", quantity=3)
    assert bad.risk_ok is False and "Not enough cash" in bad.risk_reason


@pytest.mark.parametrize(
    "ticker, qty, reason",
    [("ZZZZZ", 1, "isn't available"), ("AAPL", 0, "above zero"), ("AAPL", -2, "above zero")],
)
def test_bad_cards_are_refused(fx, ticker, qty, reason):
    with pytest.raises(CardRefused, match=reason):
        trade_card(fx.conn, fx.market, fx.user_id, ticker, "buy", quantity=qty)


def test_watchlist_card_rules(fx):
    assert watchlist_card(fx.conn, fx.user_id, "add", "pypl").ticker == "PYPL"
    with pytest.raises(CardRefused, match="already"):
        watchlist_card(fx.conn, fx.user_id, "add", "AAPL")
    with pytest.raises(CardRefused, match="isn't on your watchlist"):
        watchlist_card(fx.conn, fx.user_id, "remove", "DIS")


def test_support_never_trades(fx):
    result = support.handle_message(fx.user_id, "Buy 1 AAPL for me", conn=fx.conn, market=fx.market)
    assert result.proposals == [] and "Copper" in result.reply


def test_support_handoff(fx):
    result = support.handle_message(
        fx.user_id, "I want to talk to a person", conn=fx.conn, market=fx.market
    )
    assert [a.kind for a in result.actions] == ["handoff"]
    assert "(704) 555-0188" in result.reply
