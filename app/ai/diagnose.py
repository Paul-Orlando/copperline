"""The owner's AI key check (Operations view only): why might AI calls be refused?

Never returns the key. It reports facts about the loaded value (set, length, prefix, stray
characters, last 4), asks OpenRouter's key endpoint whether it accepts it, shows the exact request
the app's AI client builds (captured before it leaves, so nothing is sent to the model), and lists
settings and environment variables that differ from a local run.
"""

import json
import os

import httpx

from app.ai.client import AIClient, AIError
from app.settings import Settings

# OpenRouter's key prefix, split so the secrets test (tests/test_secrets.py) can keep flagging any
# tracked file that contains it whole.
PREFIX = "sk-" + "or-v1-"
QUOTES = "\"'“”‘’`"
# Settings that shape the AI request, shown with their values (none of them is secret).
REQUEST_SETTINGS = (
    "app_url",
    "openrouter_base_url",
    "openrouter_model",
    "openrouter_provider",
    "openrouter_reasoning_effort",
    "openrouter_max_tokens",
    "openrouter_timeout",
)
SECRET_SETTINGS = ("openrouter_api_key", "session_secret", "ops_passcode")
# Environment variables that can change an HTTP request from Python without any app setting.
ENV_THAT_CAN_CHANGE_REQUESTS = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
    "OPENAI_BASE_URL",
    "OPENAI_API_KEY",
    "OPENAI_ORG_ID",
    "OPENAI_PROJECT_ID",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE",
)


def key_facts(key: str) -> dict:
    """Facts about a key that help spot a bad paste, without revealing it."""
    return {
        "set": bool(key),
        "length": len(key),
        "starts_with_sk_or_v1": key.startswith(PREFIX),
        "has_spaces": " " in key or "\t" in key,
        "has_line_breaks": "\n" in key or "\r" in key,
        "has_quotes": any(q in key for q in QUOTES),
        "has_other_unusual_characters": any(
            not (ch.isascii() and ch.isprintable()) for ch in key if ch not in " \t\r\n"
        ),
        "space_at_either_end": key != key.strip(),
        "last_4": key[-4:] if len(key) >= 12 else "",
    }


def check_with_openrouter(settings: Settings, transport: httpx.BaseTransport | None = None) -> dict:
    """GET <base URL>/key with the loaded key: does OpenRouter accept it, and its limits."""
    key = settings.openrouter_api_key
    url = settings.openrouter_base_url.rstrip("/") + "/key"
    if not key:
        return {"url": url, "status": None, "accepted": False, "detail": "No key is set."}
    try:
        with httpx.Client(transport=transport, timeout=10) as client:
            res = client.get(url, headers={"Authorization": f"Bearer {key}"})
    except httpx.HTTPError as exc:
        return {"url": url, "status": None, "accepted": False, "detail": f"Request failed: {exc}"}
    result = {"url": url, "status": res.status_code, "accepted": res.status_code == 200}
    try:
        body = res.json()
    except ValueError:
        body = {}
    if res.status_code == 200:
        data = body.get("data", {}) if isinstance(body, dict) else {}
        for name in ("label", "limit", "limit_remaining", "limit_reset", "usage", "usage_monthly"):
            result[name] = data.get(name)
    else:
        error = body.get("error", {}) if isinstance(body, dict) else {}
        message = error.get("message") if isinstance(error, dict) else None
        result["detail"] = str(message or res.text)[:200].replace(key, "[key]")
    return result


def ai_request(settings: Settings) -> dict:
    """The exact request the app's AI client builds for a call, captured before it's sent."""
    key = settings.openrouter_api_key
    captured: dict = {}

    def capture(request: httpx.Request) -> httpx.Response:
        """Record the request and answer it locally: nothing goes to OpenRouter."""
        captured["request"] = request
        return httpx.Response(418, json={"error": {"message": "captured, not sent"}})

    try:
        transport = httpx.MockTransport(capture)
        client = AIClient(settings, http_client=httpx.Client(transport=transport))
    except AIError as exc:
        return {"built": False, "detail": str(exc)}
    messages = [{"role": "system", "content": "check"}, {"role": "user", "content": "check"}]
    try:
        client.complete_json(messages, {"type": "object"}, "check")
    except AIError:
        pass  # the local 418 answer
    request = captured.get("request")
    if request is None:
        return {"built": False, "detail": "The AI client didn't build a request."}
    headers = {}
    for name, value in request.headers.items():
        if name.lower() == "authorization":
            scheme, _, token = value.partition(" ")
            headers[name] = (
                f"{scheme} <key: {len(token)} characters, ending {token[-4:]}>"
                if token
                else value.replace(key, "[key]")
            )
            headers["authorization_is_bearer_and_exact_key"] = scheme == "Bearer" and token == key
        elif name.lower() in ("cookie", "x-api-key"):
            headers[name] = "[hidden]"
        else:
            headers[name] = value.replace(key, "[key]") if key else value
    body = json.loads(request.content or b"{}")
    return {
        "built": True,
        "method": request.method,
        "url": str(request.url),
        "headers": headers,
        "model": body.get("model"),
        "provider": body.get("provider"),
        "reasoning": body.get("reasoning"),
        "max_tokens": body.get("max_tokens"),
    }


def setting_differences(settings: Settings) -> dict:
    """Settings that differ from the defaults (a local run without a .env uses the defaults),
    and environment variables that can change an HTTP request."""
    changed = {}
    for name in REQUEST_SETTINGS:
        # The declared default, not Settings(): that would read the environment too.
        value, default = getattr(settings, name), Settings.model_fields[name].default
        if value != default:
            changed[name] = {"value": value, "default": default}
    secrets = {name: "set" if getattr(settings, name) else "empty" for name in SECRET_SETTINGS}
    # Each name once, in capitals (https_proxy and HTTPS_PROXY are the same setting to Python).
    env = {name.upper(): "set" for name in ENV_THAT_CAN_CHANGE_REQUESTS if os.environ.get(name)}
    return {"request_settings_changed": changed, "secrets": secrets, "environment": env}


def ai_check(settings: Settings, transport: httpx.BaseTransport | None = None) -> dict:
    """Everything for the Operations view's AI key check card."""
    return {
        "key": key_facts(settings.openrouter_api_key),
        "openrouter": check_with_openrouter(settings, transport),
        "request": ai_request(settings),
        "settings": setting_differences(settings),
    }
