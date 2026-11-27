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


def test_how_am_i_doing_is_a_real_summary_from_the_metrics(fx):
    result = ask(fx, "How am I doing?")
    assert result.reply == (
        "Your portfolio is worth $10,350.00: $550.00 in cash and $9,800.00 in positions. "
        "Unrealised P&L is up $350.00 (3.70%). Your biggest position is NVDA at 38.65% of your "
        "portfolio. Prices are simulated."
    )
    assert result.proposals == []


def test_biggest_risk_names_the_concentration_and_the_rule(fx):
    reply = ask(fx, "What's my biggest risk?").reply
    assert "NVDA at 38.65% of your portfolio ($4,000.00), so concentration is Moderate" in reply
    assert "Low under 25%, Moderate from 25% to 40%, High above 40%" in reply
    assert "Cash is 5.31%" in reply


def test_every_suggested_prompt_gets_a_useful_answer(fx):
    import re
    from pathlib import Path

    html = (Path(__file__).resolve().parent.parent / "static" / "index.html").read_text("utf-8")
    prompts = re.findall(r'data-prompt="([^"]+)"', html)
    assert len(prompts) >= 3
    generic = "I can help with your simulated portfolio"
    for prompt in prompts:
        result = ask(fx, prompt.replace("&#39;", "'"))
        assert generic not in result.reply, prompt
        assert "$" in result.reply, prompt  # a real figure from the server


def test_summary_for_a_new_visitor(fx):
    from app import portfolio

    portfolio.reset(fx.conn, fx.user_id)
    reply = ask(fx, "How am I doing?").reply
    assert reply.startswith("You have $10,000.00 in cash and no positions yet")


def test_fallback_answers_the_suggested_prompts_too(fx):
    result = copper.handle_message(
        fx.user_id, "How am I doing?", conn=fx.conn, market=fx.market, engine="ai", client=None
    )
    assert result.reply.startswith("The AI is unavailable right now; nothing was traded.")
    assert "Your portfolio is worth $10,350.00" in result.reply
