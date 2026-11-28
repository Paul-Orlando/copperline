"""The owner's AI key check (app/ai/diagnose.py): facts about the key without the key itself,
OpenRouter's answer, the exact request the AI client builds, and settings that differ."""

import json

import httpx
import pytest

from app.ai import diagnose
from app.settings import Settings

FAKE_KEY = diagnose.PREFIX + "0123456789abcdef" * 4  # 73 characters, ends "cdef"


def settings(**values) -> Settings:
    return Settings(_env_file=None, **{"openrouter_api_key": FAKE_KEY, **values})


def test_key_facts_never_include_the_key():
    facts = diagnose.key_facts(FAKE_KEY)
    assert facts == {
        "set": True,
        "length": 73,
        "starts_with_sk_or_v1": True,
        "has_spaces": False,
        "has_line_breaks": False,
        "has_quotes": False,
        "has_other_unusual_characters": False,
        "space_at_either_end": False,
        "last_4": "cdef",
    }
    assert FAKE_KEY not in json.dumps(facts)


@pytest.mark.parametrize(
    "key, flag",
    [
        (f'"{FAKE_KEY}"', "has_quotes"),
        (f"{FAKE_KEY}\n", "has_line_breaks"),
        (f" {FAKE_KEY}", "space_at_either_end"),
        (f"Bearer {FAKE_KEY}", "has_spaces"),
        (FAKE_KEY + "​", "has_other_unusual_characters"),  # a zero-width space
    ],
)
def test_key_facts_spot_a_bad_paste(key, flag):
    assert diagnose.key_facts(key)[flag] is True


def test_no_key():
    facts = diagnose.key_facts("")
    assert facts["set"] is False and facts["length"] == 0 and facts["last_4"] == ""
    assert diagnose.check_with_openrouter(settings(openrouter_api_key=""))["detail"] == (
        "No key is set."
    )


def test_openrouter_accepts_the_key():
    seen = {}

    def answer(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        data = {"label": "staging", "limit": 5, "limit_remaining": 4.2, "usage": 0.8}
        return httpx.Response(200, json={"data": data})

    result = diagnose.check_with_openrouter(settings(), httpx.MockTransport(answer))
    assert seen == {"url": "https://openrouter.ai/api/v1/key", "auth": f"Bearer {FAKE_KEY}"}
    assert result["status"] == 200 and result["accepted"] is True
    assert (result["label"], result["limit"], result["usage"]) == ("staging", 5, 0.8)
    assert FAKE_KEY not in json.dumps(result)


def test_openrouter_refuses_the_key():
    def refuse(request):
        return httpx.Response(401, json={"error": {"message": "User not found.", "code": 401}})

    result = diagnose.check_with_openrouter(settings(), httpx.MockTransport(refuse))
    assert result["status"] == 401 and result["accepted"] is False
    assert result["detail"] == "User not found."


def test_the_ai_request_is_captured_not_sent():
    request = diagnose.ai_request(settings(app_url="https://copperline-staging.up.railway.app"))
    assert request["built"] is True
    assert request["method"] == "POST"
    assert request["url"] == "https://openrouter.ai/api/v1/chat/completions"
    headers = request["headers"]
    assert headers["authorization"] == "Bearer <key: 73 characters, ending cdef>"
    assert headers["authorization_is_bearer_and_exact_key"] is True
    assert headers["http-referer"] == "https://copperline-staging.up.railway.app"
    assert headers["x-title"] == "Copperline"
    assert request["model"] == "openai/gpt-oss-120b"
    assert request["provider"] == {
        "order": ["cerebras"],
        "allow_fallbacks": False,
        "require_parameters": True,
    }
    assert FAKE_KEY not in json.dumps(request)


def test_setting_differences_and_environment(monkeypatch):
    for name in diagnose.ENV_THAT_CAN_CHANGE_REQUESTS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example:3128")
    custom = settings(app_url="https://copperline-staging.up.railway.app", openrouter_timeout=10)
    diff = diagnose.setting_differences(custom)
    assert diff["request_settings_changed"] == {
        "app_url": {
            "value": "https://copperline-staging.up.railway.app",
            "default": "http://localhost:8000",
        },
        "openrouter_timeout": {"value": 10.0, "default": 30},
    }
    assert diff["secrets"] == {
        "openrouter_api_key": "set",
        "session_secret": "empty",
        "ops_passcode": "empty",
    }
    assert diff["environment"] == {"HTTPS_PROXY": "set"}  # the value is never shown


def test_ai_check_is_owner_only_and_never_shows_the_key(make_client, monkeypatch):
    monkeypatch.setattr(
        diagnose,
        "check_with_openrouter",
        lambda s, transport=None: {"url": "u", "status": 401, "accepted": False, "detail": "x"},
    )
    client = make_client(ops_passcode="copper-owner-passcode", openrouter_api_key=FAKE_KEY)
    assert client.get("/api/ops/ai-check").status_code == 401  # no owner session
    client.post("/api/ops/login", json={"passcode": "copper-owner-passcode"})
    res = client.get("/api/ops/ai-check")
    assert res.status_code == 200
    body = res.json()
    assert body["key"]["last_4"] == "cdef" and body["key"]["length"] == 73
    assert body["request"]["headers"]["authorization_is_bearer_and_exact_key"] is True
    assert FAKE_KEY not in res.text
    assert make_client().get("/api/ops/ai-check").status_code == 404  # off without a passcode
