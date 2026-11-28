"""The context guard: the visitor's data must be in the prompt before a call, the provider's
prompt tokens must not fall far below what was sent, and each turn stores a fingerprint of the
full prompt with the prompt version. A fake model reports low prompt tokens."""

import json
import logging
import re

import pytest

from app import db
from app.agents import copper, copper_prompt
from app.agents import support as support_agent
from app.ai import context_guard
from app.ai.client import AIError
from app.copper_api import copper_client
from app.main import app
from eval import fixture
from tests.fakes import FakeModel, ai_settings, reply, support_respond

SHA256 = re.compile(r"^[0-9a-f]{64}$")
SECRET_REPLY = "The provider answered without your data."  # must never reach the visitor
LOW = 100  # prompt tokens: far below any real Copper or Support prompt


@pytest.fixture
def fx():
    f = fixture.build()
    yield f
    f.close()


def ask_copper(fx, model, message="How am I doing?"):
    return copper.handle_message(
        fx.user_id,
        message,
        conn=fx.conn,
        market=fx.market,
        engine="ai",
        client=model.client(),
    )


def ask_support(fx, model, message="How do I set an alert?"):
    settings = ai_settings()
    return support_agent.handle_message(
        fx.user_id,
        message,
        conn=fx.conn,
        market=fx.market,
        engine="ai",
        client=model.client(settings),
        settings=settings,
    )


def copper_messages(fx) -> list[dict]:
    """The prompt Copper assembles for this visitor (captured from a normal call)."""
    model = FakeModel(reply("Fine."))
    ask_copper(fx, model)
    return model.bodies[0]["messages"]


# --- the pieces ---------------------------------------------------------------------------------


def test_both_prompts_end_with_the_data_marker():
    assert copper_prompt.RULES.endswith(context_guard.DATA_MARKER)
    assert support_agent.RULES.endswith(context_guard.DATA_MARKER)


def test_fingerprint_covers_every_message():
    messages = [{"role": "system", "content": "rules"}, {"role": "user", "content": "hi"}]
    first = context_guard.fingerprint(messages)
    assert SHA256.match(first)
    assert context_guard.fingerprint([dict(m) for m in messages]) == first
    changed = [messages[0], {"role": "user", "content": "hi!"}]
    assert context_guard.fingerprint(changed) != first
    assert context_guard.fingerprint(messages[:1]) != first


def test_estimate_and_threshold():
    messages = [{"role": "system", "content": "x" * 4000}, {"role": "user", "content": "y" * 40}]
    estimate = context_guard.estimate_prompt_tokens(messages)
    assert estimate == 1000 + 10 + 2 * context_guard.TOKENS_PER_MESSAGE
    assert not context_guard.context_dropped(estimate, estimate, 0.6)
    assert not context_guard.context_dropped(int(0.6 * estimate) + 1, estimate, 0.6)
    assert context_guard.context_dropped(int(0.6 * estimate) - 1, estimate, 0.6)
    assert context_guard.context_dropped(0, estimate, 0.6)


def test_copper_data_block_must_hold_cash_positions_and_prices(fx):
    messages = copper_messages(fx)
    assert context_guard.missing_data(messages, "copper") is None
    rules, data = messages[0]["content"].split(context_guard.DATA_MARKER)
    context = json.loads(data)

    def without(change) -> list[dict]:
        ctx = json.loads(data)
        change(ctx)
        system = {"role": "system", "content": rules + context_guard.DATA_MARKER + json.dumps(ctx)}
        return [system, *messages[1:]]

    # No positions is fine: an empty list says "no positions".
    assert (
        context_guard.missing_data(without(lambda c: c["portfolio"].update(positions=[])), "copper")
        is None
    )
    assert "cash" in context_guard.missing_data(
        without(lambda c: c["portfolio"].pop("cash")), "copper"
    )
    assert "positions" in context_guard.missing_data(
        without(lambda c: c["portfolio"].pop("positions")), "copper"
    )
    assert "prices" in context_guard.missing_data(without(lambda c: c.pop("prices")), "copper")
    assert "prices" in context_guard.missing_data(without(lambda c: c.update(prices={})), "copper")
    assert "cash" in context_guard.missing_data(without(lambda c: c.pop("portfolio")), "copper")
    rules_only = [{"role": "system", "content": rules}, *messages[1:]]
    assert context_guard.missing_data(rules_only, "copper") == "the DATA block"
    cut = [{"role": "system", "content": messages[0]["content"][:-40]}, *messages[1:]]
    assert "not valid JSON" in context_guard.missing_data(cut, "copper")
    assert context["portfolio"]["positions"]  # the fixture visitor holds positions


def test_support_needs_cash_and_positions_but_not_prices():
    data = {"account": {"cash": 550.0, "positions": []}}
    system = support_agent.RULES + json.dumps(data)
    assert context_guard.missing_data([{"role": "system", "content": system}], "support") is None
    data["account"].pop("cash")
    system = support_agent.RULES + json.dumps(data)
    assert "cash" in context_guard.missing_data([{"role": "system", "content": system}], "support")


# --- the AI client ------------------------------------------------------------------------------


def test_low_prompt_tokens_raise_context_dropped_without_a_retry(fx, caplog):
    model = FakeModel(reply(SECRET_REPLY), prompt_tokens=LOW)
    client = model.client()
    messages = copper_messages(fx)
    with caplog.at_level(logging.WARNING, logger="copperline.ai"):
        with pytest.raises(AIError) as raised:
            client.complete_json(messages, copper_prompt.REPLY_SCHEMA, "copper_reply")
    exc = raised.value
    assert exc.kind == "context_dropped"
    assert len(model.requests) == 1  # never retried
    [call] = exc.calls
    assert call.prompt_tokens == LOW and call.cost_usd > 0  # the cost still counts
    assert call.prompt_tokens_estimate == context_guard.estimate_prompt_tokens(messages)
    assert call.error.startswith("context_dropped")
    assert any("Context may have been dropped" in m for m in caplog.messages)


def test_the_threshold_comes_from_settings(fx):
    messages = copper_messages(fx)
    estimate = context_guard.estimate_prompt_tokens(messages)
    just_over = FakeModel(reply("Fine."), prompt_tokens=int(0.6 * estimate) + 1)
    just_over.client().complete_json(messages, copper_prompt.REPLY_SCHEMA, "copper_reply")
    just_under = FakeModel(reply("Fine."), prompt_tokens=int(0.6 * estimate) - 1)
    with pytest.raises(AIError, match="context may have been dropped"):
        just_under.client().complete_json(messages, copper_prompt.REPLY_SCHEMA, "copper_reply")
    stricter = FakeModel(reply("Fine."), prompt_tokens=int(0.6 * estimate) + 1)
    with pytest.raises(AIError):
        stricter.client(ai_settings(context_min_token_ratio=0.9)).complete_json(
            messages, copper_prompt.REPLY_SCHEMA, "copper_reply"
        )


def test_real_size_prompts_pass(fx):
    """The default fake reports what real calls did (about 1.2 times the estimate)."""
    result = ask_copper(fx, FakeModel(reply("Fine.")))
    assert result.fallback is None and result.reply == "Fine."


# --- Copper ---------------------------------------------------------------------------------------


def test_copper_low_prompt_tokens_use_the_scripted_fallback(fx):
    model = FakeModel(reply(SECRET_REPLY), prompt_tokens=LOW)
    result = ask_copper(fx, model)
    assert SECRET_REPLY not in result.reply
    assert result.reply.startswith(copper.UNAVAILABLE)
    assert result.fallback == "context_dropped"
    assert len(model.requests) == 1
    [check] = [c for c in result.checks if c["name"] == "context"]
    assert not check["passed"] and "context may have been dropped" in check["detail"]
    assert result.prompt_hash == context_guard.fingerprint(model.bodies[0]["messages"])
    assert result.prompt_version == copper_prompt.PROMPT_VERSION


def test_copper_makes_no_call_when_the_data_is_missing(fx, monkeypatch):
    monkeypatch.setattr(
        copper, "system_message", lambda context: {"role": "system", "content": copper_prompt.RULES}
    )
    model = FakeModel(reply(SECRET_REPLY))
    result = ask_copper(fx, model)
    assert model.requests == []
    assert result.fallback == "context_missing"
    assert SECRET_REPLY not in result.reply and result.reply.startswith(copper.UNAVAILABLE)
    [check] = [c for c in result.checks if c["name"] == "context"]
    assert "no AI call was made" in check["detail"]
    assert SHA256.match(result.prompt_hash)


def test_copper_stores_the_fingerprint_of_the_full_prompt(fx):
    model = FakeModel(reply("Fine."))
    history = [{"role": "user", "content": "Hi"}, {"role": "assistant", "content": "Hello!"}]
    result = copper.handle_message(
        fx.user_id,
        "How am I doing?",
        history,
        conn=fx.conn,
        market=fx.market,
        engine="ai",
        client=model.client(),
    )
    sent = model.bodies[0]["messages"]
    assert [m["role"] for m in sent] == ["system", "user", "assistant", "user"]
    assert result.prompt_hash == context_guard.fingerprint(sent)
    assert result.prompt_version == copper_prompt.PROMPT_VERSION
    assert result.as_dict()["prompt_hash"] == result.prompt_hash


# --- Copperline Support ---------------------------------------------------------------------------


def test_support_low_prompt_tokens_use_the_scripted_fallback(fx):
    model = FakeModel({"reply": SECRET_REPLY, "actions": []}, prompt_tokens=LOW)
    result = ask_support(fx, model)
    assert SECRET_REPLY not in result.reply
    assert result.reply.startswith(support_agent.UNAVAILABLE)
    assert result.fallback == "context_dropped"
    assert len(model.requests) == 1
    assert result.prompt_hash == context_guard.fingerprint(model.bodies[0]["messages"])
    assert result.prompt_version == support_agent.PROMPT_VERSION


def test_support_makes_no_call_when_the_data_is_missing(fx, monkeypatch):
    monkeypatch.setattr(
        support_agent,
        "system_message",
        lambda context: {"role": "system", "content": support_agent.RULES + "{}"},
    )
    model = FakeModel({"reply": SECRET_REPLY, "actions": []})
    result = ask_support(fx, model)
    assert model.requests == []
    assert result.fallback == "context_missing"
    assert SECRET_REPLY not in result.reply


# --- stored turns, "Why did ... do that?" and the Operations view --------------------------------


def use(model: FakeModel) -> FakeModel:
    app.dependency_overrides[copper_client] = lambda: model.client(ai_settings())
    return model


def stored(tmp_path, table: str) -> list:
    conn = db.connect(str(tmp_path / "test.db"))
    try:
        return conn.execute(
            f"SELECT prompt_hash, prompt_version, fallback FROM {table} ORDER BY id"  # noqa: S608
        ).fetchall()
    finally:
        conn.close()


def test_turns_store_the_fingerprint_and_the_audit_explains_a_drop(tmp_path, make_client):
    client = make_client(ops_passcode="copper-owner-passcode")
    ok = use(FakeModel(reply("Prices in Copperline are simulated.")))
    client.post("/api/copper/messages", json={"message": "Is it real?"})
    use(FakeModel(reply(SECRET_REPLY), prompt_tokens=LOW))
    turn = client.post("/api/copper/messages", json={"message": "How am I doing?"}).json()["turn"]
    assert SECRET_REPLY not in turn["reply"] and turn["fallback"] is True

    rows = stored(tmp_path, "copper_turns")
    assert rows[0]["prompt_hash"] == context_guard.fingerprint(ok.bodies[0]["messages"])
    assert [r["prompt_version"] for r in rows] == [copper_prompt.PROMPT_VERSION] * 2
    assert SHA256.match(rows[1]["prompt_hash"]) and rows[1]["fallback"] == "context_dropped"

    details = client.get(f"/api/copper/turns/{turn['id']}/details").json()
    sections = {s["title"]: " ".join(s["items"]) for s in details["sections"]}
    assert "Context may have been dropped" in sections["The AI call"]
    assert f"{LOW} tokens in" in sections["The AI call"]
    assert f"fingerprint {rows[1]['prompt_hash'][:12]}" in sections["The AI call"]
    assert "context may have been dropped" in sections["Checks"]

    # Support, too: a drop, then the Operations view counts both.
    use(FakeModel({"reply": SECRET_REPLY, "actions": []}, prompt_tokens=LOW))
    res = client.post("/api/support/messages", json={"message": "How do I set an alert?"})
    support_turn = res.json()["turn"]
    assert SECRET_REPLY not in support_turn["reply"]
    [row] = stored(tmp_path, "support_turns")
    assert row["fallback"] == "context_dropped" and SHA256.match(row["prompt_hash"])
    assert row["prompt_version"] == support_agent.PROMPT_VERSION
    why = client.get(f"/api/support/turns/{support_turn['id']}/details").json()
    assert "Context may have been dropped" in json.dumps(why)

    client.post("/api/ops/login", json={"passcode": "copper-owner-passcode"})
    health = client.get("/api/ops/summary").json()["ai_health"]
    assert health["context_dropped"] == 2 and health["context_missing"] == 0


def test_scripted_turns_have_no_fingerprint(tmp_path, client):
    client.post("/api/copper/messages", json={"message": "How am I doing?"})  # no API key
    [row] = stored(tmp_path, "copper_turns")
    assert row["prompt_hash"] is None and row["fallback"] == "no_key"


def test_the_fake_support_model_still_answers(fx):
    """The default fake keeps working for Support's real-size prompt."""
    model = FakeModel(respond=lambda body: support_respond(model.last_user_message(body)))
    result = ask_support(fx, model)
    assert result.fallback is None and "Add alert" in result.reply
