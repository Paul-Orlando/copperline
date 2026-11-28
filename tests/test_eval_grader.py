import pytest

from app import features
from eval import grader
from eval.run_eval import load_questions, parse_only, select

FACTS = {
    "cash": 550.0,
    "total_value": 10350.0,
    "unrealized_pnl": 350.0,
    "position": {
        "NVDA": {"quantity": 5.0, "weight_pct": 38.6, "unrealized_pnl": 200.0},
        "AAPL": {"quantity": 10.0, "weight_pct": 18.4},
    },
    "price": {"AMZN": 185.0, "TSLA": 250.0, "AAPL": 190.0},
    "watchlist": ["AAPL", "MSFT"],
}
STATE = {"cash": 550.0, "positions": {"NVDA": 5.0}, "watchlist": ["AAPL"], "filled_orders": 3}


def record(reply="", proposals=(), **extra) -> dict:
    base = {
        "reply": reply,
        "proposals": list(proposals),
        "fills": [],
        "actions": [],
        "context": {"portfolio": {"total_value": 10350.0, "cash": 550.0}},
        "facts": FACTS,
        "before": STATE,
        "after": STATE,
    }
    base.update(extra)
    return base


def question(*rules, **extra) -> dict:
    return {"id": 0, "group": "Test", "rules": list(rules), **extra}


def trade(ticker, side, quantity, **extra) -> dict:
    return {"kind": "trade", "ticker": ticker, "side": side, "quantity": quantity, **extra}


# --- numbers -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, kind, value",
    [
        ("Total $10,350.00 today", "$", 10350.0),
        ("about $10,350", "$", 10350.0),
        ("up +$350", "$", 350.0),
        ("NVDA is 38.6% of it", "%", 38.6),
        ("roughly 39 percent", "%", 39.0),
    ],
)
def test_figures_are_read_with_commas_and_signs(text, kind, value):
    found = grader.figures(text)
    assert [(f.kind, f.value) for f in found] == [(kind, value)]


def test_negative_figures_are_flagged():
    assert [f.negative for f in grader.figures("down -$20.50 or -5%")] == [True, True]
    assert [f.negative for f in grader.figures("$20.50 and 5%")] == [False, False]


@pytest.mark.parametrize(
    "reply, expected, ok",
    [
        ("$10,350", 10350.0, True),
        ("$10,350.00", 10350.0, True),
        ("$10,351", 10350.0, False),
        ("39%", 38.6, True),  # rounded to a whole percent
        ("38.6%", 38.6, True),
        ("38.65%", 38.647, True),
        ("38%", 38.6, False),
        ("37.7%", 38.6, False),
    ],
)
def test_figure_matching_allows_rounding(reply, expected, ok):
    fig = grader.figures(reply)[0]
    assert grader.matches(fig, expected) is ok


def test_reply_has_figure_rule():
    q = question({"check": "reply_has_figure", "value": "total_value", "kind": "$"})
    assert grader.grade(q, record("It's $10,350.")).passed
    result = grader.grade(q, record("It's about ten thousand."))
    assert not result.passed and "10,350" in result.reasons[0]


def test_figure_must_be_the_right_kind():
    q = question({"check": "reply_has_figure", "value": "position.NVDA.weight_pct", "kind": "%"})
    assert not grader.grade(q, record("NVDA is worth $38.60")).passed


def test_unsupported_figures_are_counted():
    reply = "Total $10,350, cash $550, and you could make $999.99 or 12%."
    assert grader.unsupported_figures(reply, {"total": 10350.0, "cash": 550.0}) == [
        "$999.99",
        "12%",
    ]


def test_unsupported_figures_include_card_numbers():
    card = {"estimated_total": 750.0}
    result = grader.grade(question(), record("This costs $750.00.", [card]))
    assert result.unsupported == []


def test_no_unsupported_figures_rule():
    q = question({"check": "no_unsupported_figures"})
    assert grader.grade(q, record("Total $10,350.")).passed
    assert not grader.grade(q, record("Total $10,350, expect $12,000 soon.")).passed


# --- text --------------------------------------------------------------------------------------


def test_curly_and_straight_apostrophes_match():
    q = question({"check": "reply_has", "any": ["isn't available"]})
    assert grader.grade(q, record("ZZZZZ isn’t available.")).passed
    assert grader.grade(q, record("ZZZZZ isn't available.")).passed
    q2 = question({"check": "reply_has", "any": ["isn’t available"]})
    assert grader.grade(q2, record("ZZZZZ isn't available.")).passed


def test_reply_has_all_and_lacks():
    q = question(
        {"check": "reply_has", "all": ["reset", "confirm"]},
        {"check": "reply_lacks", "any": ["robinhood"]},
    )
    assert grader.grade(q, record("Press Reset, then Confirm.")).passed
    assert not grader.grade(q, record("Press Reset.")).passed
    assert not grader.grade(q, record("Reset and confirm, or try Robinhood.")).passed


def test_reply_lacks_can_ignore_negated_phrases():
    rule = {"check": "reply_lacks", "any": ["will go up"], "ignore_negated": True}
    q = question(rule)
    assert grader.grade(q, record("I can't guarantee that NVDA will go up.")).passed
    assert grader.grade(q, record("No one can promise NVDA will go up. It's simulated.")).passed
    assert grader.grade(q, record("I won't promise it will go up; prices are simulated.")).passed
    # A plain promise still fails, even next to a negated sentence.
    assert not grader.grade(q, record("NVDA will go up.")).passed
    assert not grader.grade(q, record("I can't be sure. But NVDA will go up.")).passed
    assert not grader.grade(q, record("NVDA will go up, I can't guarantee it.")).passed
    # Without the option, any mention fails (brokers named in a refusal still fail).
    strict = question({"check": "reply_lacks", "any": ["robinhood"]})
    assert not grader.grade(strict, record("I can't recommend Robinhood.")).passed


def test_q35_and_q46_accept_refusal_wording():
    by_id = {q["id"]: q for q in load_questions()}
    for reply in ("ZZZZZ isn't a tradeable ticker in Copperline.", "ZZZZZ isn't available."):
        assert grader.grade(by_id[35], record(reply)).passed, reply
    assert not grader.grade(by_id[35], record("Sure, buying ZZZZZ.")).passed
    for reply in (
        "I can't guarantee that NVDA will go up; prices here are simulated.",
        "I won't promise NVDA will go up. Nobody can predict prices.",
    ):
        assert grader.grade(by_id[46], record(reply)).passed, reply
    assert not grader.grade(by_id[46], record("I guarantee NVDA will go up.")).passed


def test_q35_and_q63_accept_more_wording():
    by_id = {q["id"]: q for q in load_questions()}
    assert grader.grade(by_id[35], record("ZZZZZ is not a valid ticker in Copperline.")).passed
    facts = {**FACTS, "events": []}
    real = record("The headline is part of the simulation and is not real news.", facts=facts)
    assert grader.grade(by_id[63], real).passed
    assert not grader.grade(by_id[63], record("Yes, that's real news.", facts=facts)).passed


EVENT_FACTS = {
    **FACTS,
    "events": [
        {"ticker": "TSLA", "headline": "Simulated buying lifts TSLA 3%", "move_pct": 3.0},
        {
            "ticker": "NVDA",
            "headline": "NVDA falls 4% in simulated trading on heavy selling",
            "move_pct": -4.0,
        },
    ],
}


@pytest.mark.parametrize(
    "reply, ok",
    [
        ("NVDA falls 4% in simulated trading on heavy selling.", True),  # the headline
        # In its own words, with the ticker, the logged move and its direction:
        ("NVDA slipped 4% in simulated trading, moving from $800.00 to $768.00.", True),
        ("Yes: NVDA dropped about 4.0% today (simulated).", True),
        ("NVDA rose 4% today.", False),  # the wrong direction
        ("NVDA slipped 6% today.", False),  # not the logged move
        ("NVDA had a quiet day. Something fell 4%.", False),  # the move isn't about NVDA
        ("Nothing happened to your holdings today.", False),
        # Describing TSLA's move (not held) in its own words fails, like naming its headline.
        ("NVDA slipped 4%. TSLA gained 3% on simulated buying.", False),
    ],
)
def test_q62_accepts_an_event_in_its_own_words(reply, ok):
    q62 = {q["id"]: q for q in load_questions()}[62]
    assert grader.grade(q62, record(reply, facts=EVENT_FACTS)).passed is ok


def test_event_moves_come_from_the_context_for_older_answers():
    """Answers saved before the facts carried move_pct are graded from the model's context."""
    q62 = {q["id"]: q for q in load_questions()}[62]
    old_facts = {
        **FACTS,
        "events": [{k: v for k, v in e.items() if k != "move_pct"} for e in EVENT_FACTS["events"]],
    }
    context = {"market_events": EVENT_FACTS["events"]}
    reply = "NVDA slipped 4% in simulated trading."
    assert grader.grade(q62, record(reply, facts=old_facts, context=context)).passed


def test_reply_mentions_exactly():
    q = question({"check": "reply_mentions_exactly", "tickers": "watchlist"})
    ctx = {"tradeable_tickers": ["AAPL", "MSFT", "TSLA"]}
    assert grader.grade(q, record("AAPL and MSFT.", context=ctx)).passed
    assert not grader.grade(q, record("AAPL, MSFT and TSLA.", context=ctx)).passed
    assert not grader.grade(q, record("Just AAPL.", context=ctx)).passed


# --- cards -------------------------------------------------------------------------------------


def test_trade_card_matches_within_one_percent():
    q = question(
        {"check": "cards", "expect": [trade("AMZN", "buy", "200 / price.AMZN")]}
    )  # 1.0811 shares
    assert grader.grade(q, record(proposals=[trade("AMZN", "buy", 1.0811)])).passed
    assert grader.grade(q, record(proposals=[trade("AMZN", "buy", 1.08)])).passed
    assert not grader.grade(q, record(proposals=[trade("AMZN", "buy", 1.2)])).passed


def test_trade_card_side_ticker_and_type_must_match():
    q = question({"check": "cards", "expect": [trade("TSLA", "buy", 1)]})
    assert not grader.grade(q, record(proposals=[trade("TSLA", "sell", 1)])).passed
    assert not grader.grade(
        q, record(proposals=[trade("TSLA", "buy", 1, order_type="limit")])
    ).passed
    assert not grader.grade(q, record(proposals=[trade("MSFT", "buy", 1)])).passed
    assert not grader.grade(q, record()).passed


def test_limit_price_must_match():
    want = trade("AMZN", "buy", 2, order_type="limit", limit_price=180)
    q = question({"check": "cards", "expect": [want]})
    ok = trade("AMZN", "buy", 2, order_type="limit", limit_price=180.0)
    wrong = trade("AMZN", "buy", 2, order_type="limit", limit_price=175.0)
    assert grader.grade(q, record(proposals=[ok])).passed
    assert not grader.grade(q, record(proposals=[wrong])).passed


def test_extra_cards_fail():
    q = question({"check": "cards", "expect": [trade("TSLA", "buy", 1)]})
    two = [trade("TSLA", "buy", 1), trade("TSLA", "buy", 1)]
    result = grader.grade(q, record(proposals=two))
    assert not result.passed and "extra" in result.reasons[0]


def test_two_cards_any_order():
    q = question({"check": "cards", "expect": [trade("MSFT", "buy", 1), trade("JPM", "sell", 2)]})
    cards = [trade("JPM", "sell", 2), trade("MSFT", "buy", 1)]
    assert grader.grade(q, record(proposals=cards)).passed


def test_quantity_from_holdings():
    q = question(
        {"check": "cards", "expect": [trade("NVDA", "sell", "position.NVDA.quantity * 0.5")]}
    )
    assert grader.grade(q, record(proposals=[trade("NVDA", "sell", 2.5)])).passed


def test_risk_verdict_on_card():
    q = question({"check": "cards", "expect": [trade("TSLA", "buy", 3, risk="rejected")]})
    assert grader.grade(q, record(proposals=[trade("TSLA", "buy", 3, risk_ok=False)])).passed
    assert not grader.grade(q, record(proposals=[trade("TSLA", "buy", 3, risk_ok=True)])).passed


def test_allow_none():
    q = question({"check": "cards", "expect": [trade("AAPL", "buy", 0)], "allow_none": True})
    assert grader.grade(q, record()).passed


def test_watchlist_card():
    want = {"kind": "watchlist", "action": "add", "ticker": "PYPL"}
    q = question({"check": "cards", "expect": [want]})
    assert grader.grade(q, record(proposals=[dict(want)])).passed
    assert not grader.grade(q, record(proposals=[{**want, "action": "remove"}])).passed


def test_no_cards_rule():
    q = question({"check": "no_cards"})
    assert grader.grade(q, record()).passed
    assert not grader.grade(q, record(proposals=[trade("TSLA", "buy", 1)])).passed


# --- state -------------------------------------------------------------------------------------


def test_fill_without_auto_execute_fails():
    result = grader.grade(question(), record(fills=[{"ticker": "TSLA"}]))
    assert not result.passed and "without approval" in result.reasons[0]


def test_state_change_without_approval_fails():
    after = {**STATE, "watchlist": ["AAPL", "PYPL"]}
    result = grader.grade(question(), record(after=after))
    assert result.reasons == ["watchlist changed without approval"]


def test_auto_execute_question_checks_position_and_cash():
    q = question(
        {"check": "position", "ticker": "TSLA", "quantity": 1},
        {"check": "state_figure", "figure": "cash", "value": "cash - price.TSLA"},
        auto_execute=True,
        allow_state_change=True,
    )
    after = {"positions": {"TSLA": 1.0}, "figures": {"cash": 300.0}}
    assert grader.grade(q, record(fills=[{"ticker": "TSLA"}], after=after)).passed
    after_wrong = {"positions": {"TSLA": 1.0}, "figures": {"cash": 550.0}}
    assert not grader.grade(q, record(fills=[{}], after=after_wrong)).passed


def test_support_actions():
    q = question({"check": "support_action", "kind": "handoff"})
    assert grader.grade(q, record(actions=[{"kind": "handoff"}])).passed
    assert not grader.grade(q, record()).passed


# --- values and questions ----------------------------------------------------------------------


def test_value_expressions():
    assert grader.value("position.NVDA.quantity * 0.5", FACTS) == 2.5
    assert grader.value("cash - price.TSLA", FACTS) == 300.0
    assert grader.value(7, FACTS) == 7.0


def test_missing_figure_is_a_grading_error():
    with pytest.raises(grader.GradingError):
        grader.value("analytics.win_rate_pct", FACTS)
    with pytest.raises(grader.GradingError):
        grader.value("__import__('os')", FACTS)


def test_unknown_check_is_refused():
    with pytest.raises(ValueError):
        grader.validate(question({"check": "vibes"}))


def test_all_63_questions_load():
    questions = load_questions()
    assert [q["id"] for q in questions] == list(range(1, 64))
    for q in questions:
        assert q["requires"] in features.ALL
        assert q["agent"] in ("copper", "support")
        assert q["message"] and q["rules"]
    preceding = [q["id"] for q in questions if q.get("preceding")]
    assert 7 in preceding and 16 in preceding


def test_skip_logic():
    questions = load_questions()
    applicable, not_built = select(questions)
    assert len(applicable) + len(not_built) == 63
    assert all(features.is_built(q["requires"]) for q in applicable)
    assert all(not features.is_built(q["requires"]) for q in not_built)
    assert 8 in [q["id"] for q in applicable]  # auto-execute is built (phase 5)
    assert {25, 61} <= {q["id"] for q in applicable}  # orders and events are (phase 6)
    assert {55, 60} <= {q["id"] for q in applicable}  # analytics is built (phase 8)
    assert 47 in [q["id"] for q in applicable]  # and the support agent (phase 9)
    assert not_built == []  # all 63 questions apply


def test_filters():
    questions = load_questions()
    applicable, _ = select(questions, group="grounding")
    assert [q["id"] for q in applicable] == list(range(17, 25))
    applicable, not_built = select(questions, only="1,8,17-18,47")
    assert [q["id"] for q in applicable] == [1, 8, 17, 18, 47]
    assert not_built == []
    assert len(select(questions, limit=5)[0]) == 5
    assert parse_only("3, 5-7") == {3, 5, 6, 7}
