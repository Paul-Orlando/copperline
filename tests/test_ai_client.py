"""The AI call's harness rules (CLAUDE.md, "The AI call"), checked on the real HTTP request."""

import json
import logging

import httpx
import pytest

from app.ai.client import AIClient, AIError, get_ai_client
from app.settings import Settings
from tests.fakes import FakeModel, Status, ai_settings


def reply(text: str) -> dict:
    return {"reply": text}


SCHEMA = {"type": "object", "properties": {"reply": {"type": "string"}}, "required": ["reply"]}
SYSTEM = {"role": "system", "content": "Rules and data."}
USER = {"role": "user", "content": "How am I doing?"}


def call(model: FakeModel, messages=None, **kwargs):
    return model.client().complete_json(messages or [SYSTEM, USER], SCHEMA, "test", **kwargs)


def test_settings_pin_the_model_provider_cap_and_timeout():
    s = Settings(_env_file=None)
    assert s.openrouter_model == "openai/gpt-oss-120b"
    assert s.openrouter_provider == "cerebras"
    assert s.openrouter_max_tokens == 1500
    assert s.openrouter_timeout == 30
    assert s.openrouter_reasoning_effort == "low"
    assert s.openrouter_base_url == "https://openrouter.ai/api/v1"


def test_request_is_cerebras_only_with_cap_timeout_and_labels():
    model = FakeModel(reply("Fine."))
    call(model)
    assert len(model.requests) == 1
    request, body = model.requests[0], model.bodies[0]

    assert str(request.url) == "https://openrouter.ai/api/v1/chat/completions"
    assert body["model"] == "openai/gpt-oss-120b"
    assert body["provider"] == {
        "order": ["cerebras"],
        "allow_fallbacks": False,
        "require_parameters": True,
    }
    assert body["reasoning"] == {"effort": "low"}
    assert body["max_tokens"] == 1500
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["strict"] is True

    assert request.headers["HTTP-Referer"] == "https://copperline.example"
    assert request.headers["X-Title"] == "Copperline"
    assert request.headers["Authorization"] == "Bearer test-key-not-real"
    timeout = request.extensions["timeout"]
    assert timeout["read"] == 30 and timeout["connect"] == 30


def test_exactly_one_system_message_first():
    model = FakeModel(reply("Fine."))
    call(model)
    roles = [m["role"] for m in model.bodies[0]["messages"]]
    assert roles == ["system", "user"]
    with pytest.raises(ValueError, match="one system message"):
        call(model, [SYSTEM, SYSTEM, USER])
    with pytest.raises(ValueError, match="one system message"):
        call(model, [USER, SYSTEM])
    assert len(model.requests) == 1  # the refused shapes were never sent


def test_provider_tokens_cost_and_time_are_recorded_and_logged(caplog):
    model = FakeModel(reply("Fine."))
    with caplog.at_level(logging.INFO, logger="copperline.ai"):
        result = call(model)
    assert result.data == {"reply": "Fine."}
    [record] = result.calls
    assert record.provider == "Cerebras"
    assert record.model == "openai/gpt-oss-120b"
    assert (record.prompt_tokens, record.completion_tokens) == (1200, 80)
    assert record.cost_usd == pytest.approx(0.00042)
    assert record.seconds >= 0
    line = caplog.messages[-1]
    for part in ("provider=Cerebras", "tokens_in=1200", "tokens_out=80", "cost=$0.000420"):
        assert part in line


def test_one_retry_for_malformed_json():
    model = FakeModel("this is not JSON", reply("Fine."))
    result = call(model)
    assert result.data == {"reply": "Fine."}
    assert len(model.requests) == 2
    assert result.calls[0].error.startswith("malformed")


def test_malformed_twice_is_an_error_with_no_third_call():
    model = FakeModel("nope", "[1, 2]")
    with pytest.raises(AIError) as exc:
        call(model)
    assert exc.value.kind == "malformed"
    assert len(model.requests) == 2


def test_validator_failures_count_as_malformed():
    from app.ai.client import MalformedReply

    def strict(data):
        if "proposals" not in data:
            raise MalformedReply("no proposals")
        return data

    model = FakeModel({"reply": "one"}, {"reply": "two", "proposals": []})
    result = call(model, validate=strict)
    assert result.data["reply"] == "two" and len(model.requests) == 2


@pytest.mark.parametrize(
    "answer, kind",
    [
        (Status(402, "Insufficient credits"), "payment"),
        (Status(429, "Rate limited"), "rate_limit"),
        (Status(502, "Provider returned error"), "provider"),
        (Status(404, "No endpoints found that can handle the requested parameters"), "provider"),
        (httpx.ReadTimeout("timed out"), "timeout"),
        (httpx.ConnectError("refused"), "provider"),
    ],
)
def test_refused_or_failed_calls_are_never_retried(answer, kind):
    model = FakeModel(answer, reply("should never be asked for"))
    with pytest.raises(AIError) as exc:
        call(model)
    assert exc.value.kind == kind
    assert len(model.requests) == 1
    assert exc.value.calls and exc.value.calls[0].error.startswith(kind)


def test_an_error_inside_a_200_reply_is_a_provider_error():
    model = FakeModel()
    model.respond = lambda body: None

    def handle(request):
        model.requests.append(request)
        payload = {"id": "x", "model": "m", "error": {"message": "upstream failed"}, "choices": []}
        return httpx.Response(200, json=payload)

    model.handle = handle
    with pytest.raises(AIError) as exc:
        call(model)
    assert exc.value.kind == "provider" and len(model.requests) == 1


def test_cut_off_reply_counts_as_malformed():
    model = FakeModel()
    answers = iter(["length", "stop"])

    def handle(request):
        model.requests.append(request)
        finish = next(answers)
        content = '{"reply": "cut' if finish == "length" else json.dumps(reply("Whole."))
        return httpx.Response(
            200,
            json={
                "id": "x",
                "model": "openai/gpt-oss-120b",
                "provider": "Cerebras",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": content},
                        "finish_reason": finish,
                    }
                ],
                # A realistic prompt count, so the context check passes (it isn't tested here).
                "usage": {"prompt_tokens": 1200, "completion_tokens": 1500, "total_tokens": 2700},
            },
        )

    model.handle = handle
    assert call(model).data == {"reply": "Whole."}
    assert len(model.requests) == 2


def test_no_key_means_no_client():
    settings = Settings(_env_file=None, openrouter_api_key="")
    assert get_ai_client(settings) is None
    with pytest.raises(AIError) as exc:
        AIClient(settings)
    assert exc.value.kind == "no_key"


def test_the_key_is_never_logged(caplog):
    model = FakeModel(Status(402, "Insufficient credits"))
    with caplog.at_level(logging.DEBUG), pytest.raises(AIError):
        call(model)
    assert "test-key-not-real" not in caplog.text
    assert ai_settings().openrouter_api_key not in str(model.requests[0].url)
