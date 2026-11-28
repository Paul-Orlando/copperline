"""The AI client: every AI call in Copperline goes through `AIClient.complete_json`.

Harness rules (CLAUDE.md, "The AI call"), each tested in tests/test_ai_client.py:

- OpenRouter through the OpenAI SDK; model and provider from settings: Cerebras only, fallbacks
  off, require parameters on; low reasoning effort.
- The caller passes exactly one system message (rules plus live data) and the conversation.
- Reply cap of 1,500 tokens and a 30-second timeout. The SDK's own retries are off; the only
  retry is one more call when the reply isn't the JSON asked for.
- App labels on every request (HTTP-Referer: the site address, X-Title: Copperline).
- Model, serving provider, tokens, cost and time are logged for every call.
- A refused or failed call (402, 429, timeout, any provider error) is never retried: it raises
  `AIError` with a `kind`, and the caller shows the fallback.
- A reply whose reported prompt tokens are far below the estimate of what was sent (context
  may have been dropped, app/ai/context_guard.py) is never shown: it raises AIError too.
"""

import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx
import openai

from app.agents.base import CallRecord, ProviderError
from app.ai import context_guard
from app.settings import Settings

logger = logging.getLogger("copperline.ai")

OPENROUTER_URL = "https://openrouter.ai/api/v1"
APP_TITLE = "Copperline"
JSON_ATTEMPTS = 2  # the first call plus one retry, for malformed JSON only

# Why a call failed, in words the audit log can show.
KINDS = {
    "no_key": "no API key is set",
    "payment": "the OpenRouter account is out of credit (402)",
    "rate_limit": "OpenRouter is rate-limiting requests (429)",
    "timeout": "the call took longer than the time limit",
    "provider": "the provider refused or failed the call",
    "malformed": "the reply wasn't the JSON asked for, twice",
    "budget": "the demo's daily AI budget is used up (demo-saver mode until midnight UTC)",
    "context_missing": "the visitor's data was missing from the prompt, so no AI call was made",
    "context_dropped": "context may have been dropped: the provider reported far fewer prompt "
    "tokens than were sent, so the reply wasn't shown",
}


class AIError(ProviderError):
    """A failed AI call. `kind` is one of KINDS; `calls` holds the attempts that were made."""

    def __init__(self, kind: str, detail: str = "", calls: list[CallRecord] | None = None):
        """Keep the kind (for the fallback and the audit) and the calls made."""
        super().__init__(f"{KINDS.get(kind, kind)}{': ' + detail if detail else ''}")
        self.kind = kind
        self.detail = detail
        self.calls = calls or []
        # Set by the agent when it had assembled a prompt: stored with the fallback turn.
        self.prompt_hash: str | None = None
        self.prompt_version: str | None = None


class MalformedReply(ValueError):
    """The model's reply isn't valid JSON of the expected shape."""


@dataclass
class AIReply:
    """A validated JSON reply and the calls it took (one, or two after a retry)."""

    data: dict
    calls: list[CallRecord]


class AIClient:
    """The one place the app calls the AI: OpenRouter through the OpenAI SDK."""

    def __init__(self, settings: Settings, http_client: httpx.Client | None = None):
        """Build the OpenAI client for OpenRouter (an http_client can be injected for tests)."""
        if not settings.openrouter_api_key:
            raise AIError("no_key")
        self.settings = settings
        self.model = settings.openrouter_model
        self._sdk = openai.OpenAI(
            api_key=settings.openrouter_api_key,
            base_url=settings.openrouter_base_url,
            timeout=settings.openrouter_timeout,
            max_retries=0,
            default_headers={"HTTP-Referer": settings.app_url, "X-Title": APP_TITLE},
            http_client=http_client,
        )

    def request_options(self, messages: list[dict], schema: dict, name: str) -> dict:
        """Everything sent with one call (also used by the tests)."""
        systems = [m for m in messages if m["role"] == "system"]
        if len(systems) != 1 or messages[0]["role"] != "system":
            raise ValueError("Every AI call has exactly one system message, first.")
        return {
            "model": self.model,
            "messages": messages,
            "max_tokens": self.settings.openrouter_max_tokens,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": name, "strict": True, "schema": schema},
            },
            "extra_body": {
                "provider": {
                    "order": [self.settings.openrouter_provider],
                    "allow_fallbacks": False,
                    "require_parameters": True,
                },
                "reasoning": {"effort": self.settings.openrouter_reasoning_effort},
                "usage": {"include": True},
            },
        }

    def complete_json(
        self,
        messages: list[dict],
        schema: dict,
        name: str,
        validate: Callable[[dict], dict] | None = None,
    ) -> AIReply:
        """One AI call that must return JSON matching `schema` (checked by `validate`).

        Malformed JSON gets one retry; any other failure raises AIError straight away.
        """
        options = self.request_options(messages, schema, name)
        calls: list[CallRecord] = []
        problem = ""
        for _attempt in range(JSON_ATTEMPTS):
            content, call = self._call(options, calls)
            try:
                data = _parse(content)
                if validate:
                    data = validate(data)
            except MalformedReply as exc:
                problem = str(exc)
                call.error = f"malformed: {problem}"
                logger.warning("AI reply malformed (%s); %s", problem, _call_line(call))
                continue
            return AIReply(data=data, calls=calls)
        raise AIError("malformed", problem, calls)

    def _call(self, options: dict, calls: list[CallRecord]) -> tuple[str, CallRecord]:
        """One request, logged; raises AIError on any failure (never retried here)."""
        started = time.perf_counter()
        call = CallRecord(model=self.model, provider="")
        call.prompt_tokens_estimate = context_guard.estimate_prompt_tokens(options["messages"])
        calls.append(call)
        try:
            response = self._sdk.chat.completions.create(**options)
        except openai.APITimeoutError as exc:
            raise self._failed(call, started, "timeout", str(exc), calls) from exc
        except openai.APIStatusError as exc:
            kind = {402: "payment", 429: "rate_limit"}.get(exc.status_code, "provider")
            detail = f"HTTP {exc.status_code}: {_error_message(exc)}"
            raise self._failed(call, started, kind, detail, calls) from exc
        except (openai.APIError, httpx.HTTPError) as exc:
            raise self._failed(call, started, "provider", str(exc), calls) from exc

        call.seconds = round(time.perf_counter() - started, 3)
        extra = response.model_extra or {}
        call.provider = str(extra.get("provider") or "unknown")
        call.model = response.model or self.model
        usage = response.usage
        if usage is not None:
            call.prompt_tokens = usage.prompt_tokens or 0
            call.completion_tokens = usage.completion_tokens or 0
            call.cost_usd = float((usage.model_extra or {}).get("cost") or 0.0)

        error = extra.get("error")
        if error or not response.choices:
            detail = error.get("message", str(error)) if isinstance(error, dict) else str(error)
            raise self._failed(call, started, "provider", detail or "no reply", calls)
        if usage is None:
            logger.warning("AI call reported no token usage; the context check couldn't run")
        elif context_guard.context_dropped(
            call.prompt_tokens, call.prompt_tokens_estimate, self.settings.context_min_token_ratio
        ):
            detail = (
                f"the provider reported {call.prompt_tokens:,} prompt tokens for about "
                f"{call.prompt_tokens_estimate:,} sent"
            )
            logger.warning("Context may have been dropped (%s); reply not shown", detail)
            raise self._failed(call, started, "context_dropped", detail, calls)
        choice = response.choices[0]
        logger.info("AI call ok; %s", _call_line(call))
        if choice.finish_reason == "length":
            return "", call  # cut off at the token cap: treated as malformed
        return choice.message.content or "", call

    def _failed(self, call, started, kind, detail, calls) -> AIError:
        """Record a failed call and build the AIError for it."""
        call.seconds = round(time.perf_counter() - started, 3)
        call.provider = call.provider or "none"
        call.error = f"{kind}: {detail}"[:300]
        logger.warning("AI call failed (%s); %s", kind, _call_line(call))
        return AIError(kind, detail[:300], calls)


CONTEXT_KINDS = ("context_missing", "context_dropped")


def require_visitor_data(messages: list[dict], agent: str) -> None:
    """Before a call: raise AIError("context_missing") (logged) if the system message lacks
    the visitor's data block, so no call is made and the scripted assistant answers."""
    missing = context_guard.missing_data(messages, agent)
    if missing:
        logger.warning("No AI call for %s: %s missing from the prompt", agent, missing)
        raise AIError("context_missing", f"{missing} wasn't in the system message")


def fallback_check(exc: AIError, extra: str = "") -> dict:
    """The audit line when the scripted assistant answered: the context check for the two
    context kinds, otherwise the failed AI call. `extra` is added at the end."""
    answered = "the scripted assistant answered."
    if exc.kind == "context_missing":
        name, detail = "context", f"Before the call: {exc.detail}, so no AI call was made; "
    elif exc.kind == "context_dropped":
        name = "context"
        detail = (
            f"After the call: context may have been dropped ({exc.detail}), so the AI's reply "
            "wasn't shown; "
        )
    else:
        name, detail = "ai_call", f"The AI call failed ({exc}); "
    return {"name": name, "passed": False, "detail": f"{detail}{answered}{extra}"}


def prompt_lines(row) -> list[str]:
    """The prompt version and fingerprint of a stored turn, for the "Why did ... do that?"
    views (nothing when no prompt was assembled)."""
    if not row["prompt_hash"]:
        return []
    return [
        f"Prompt {row['prompt_version']}, fingerprint {row['prompt_hash'][:12]} (a SHA-256 of "
        "everything sent, stored with this reply)."
    ]


def describe_calls(audit: dict, after_fallback: str = "") -> list[str]:
    """The AI calls of one stored turn in plain words, for the "Why did ... do that?" views.

    `after_fallback` finishes the sentence when the scripted assistant answered (Copper adds
    "so nothing was traded by the AI").
    """
    lines = []
    for call in audit.get("calls", []):
        if call["provider"] == "stub":
            lines.append("The scripted assistant answered (no AI call, no cost).")
            continue
        line = (
            f"{call['model']}, served by {call['provider']}: {call['prompt_tokens']:,} tokens "
            f"in, {call['completion_tokens']:,} out, ${call['cost_usd']:.4f}, "
            f"{call['seconds']:.1f} s."
        )
        if call.get("prompt_tokens_estimate"):
            line += f" About {call['prompt_tokens_estimate']:,} prompt tokens were sent."
        if call.get("error"):
            line += f" Problem: {call['error']}."
        lines.append(line)
    kind = audit.get("fallback")
    if kind == "budget":
        lines.insert(0, f"Demo-saver mode: {KINDS['budget']}, so no AI call was made.")
    elif kind == "context_missing":
        lines.insert(
            0,
            "Your data (cash, positions and prices) was missing from the prompt, so no AI call "
            f"was made; the scripted assistant answered{after_fallback}.",
        )
    elif kind == "context_dropped":
        lines.insert(
            0,
            "Context may have been dropped: the provider reported far fewer prompt tokens than "
            "were sent, so the AI's reply wasn't shown and the scripted assistant answered"
            f"{after_fallback}.",
        )
    elif kind:
        lines.insert(0, f"The AI was unavailable ({KINDS.get(kind, kind)}){after_fallback}.")
    return lines or ["No AI call was made."]


def _call_line(call: CallRecord) -> str:
    """The log line for one call: model, provider, tokens, cost and time."""
    return (
        f"model={call.model} provider={call.provider} tokens_in={call.prompt_tokens} "
        f"tokens_out={call.completion_tokens} cost=${call.cost_usd:.6f} seconds={call.seconds}"
    )


def _error_message(exc: openai.APIStatusError) -> str:
    """A short, safe description of a provider error (no secrets)."""
    body = exc.body if isinstance(exc.body, dict) else {}
    error = body.get("error", body) if isinstance(body, dict) else {}
    if isinstance(error, dict) and error.get("message"):
        return str(error["message"])[:200]
    return str(exc.message)[:200]


def _parse(content: str) -> dict:
    """The reply text as JSON; MalformedReply if it isn't."""
    text = (content or "").strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    if not text:
        raise MalformedReply("empty or cut-off reply")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise MalformedReply(f"not JSON ({exc.msg})") from exc
    if not isinstance(data, dict):
        raise MalformedReply("not a JSON object")
    return data


def get_ai_client(settings: Settings) -> AIClient | None:
    """The AI client for these settings, or None when no API key is set (the fallback runs)."""
    if not settings.openrouter_api_key:
        return None
    return AIClient(settings)
