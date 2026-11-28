"""Guards against the visitor's data going missing from an AI call, before or after it is sent.

Each tested in tests/test_context_guard.py:

- Before the call: the assembled system message must hold the DATA block with the visitor's
  figures (cash, positions, even if none, and, for Copper, the prices). If not, no call is made
  and the scripted assistant answers (`AIError("context_missing")`).
- After the call: the provider's reported prompt tokens are compared with an estimate of what
  was sent. Below `context_min_token_ratio` of the estimate (60% by default), the provider may
  have dropped context, so the reply isn't shown (`AIError("context_dropped")`, raised by the
  AI client). Real calls report about 1.1 to 1.25 times the estimate, so the margin is wide.
- A fingerprint (SHA-256) of the full assembled prompt is stored with each turn, with the
  prompt version.
"""

import hashlib
import json
import math

# The last line of both agents' rules: the JSON data block follows it.
DATA_MARKER = "DATA (from the Copperline server; prices simulated)\n"

CHARS_PER_TOKEN = 4  # a deliberately low estimate: real counts run above it
TOKENS_PER_MESSAGE = 4  # role and separators


def fingerprint(messages: list[dict]) -> str:
    """A SHA-256 of the whole assembled prompt (every message, in order)."""
    text = json.dumps(messages, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def estimate_prompt_tokens(messages: list[dict]) -> int:
    """About how many prompt tokens these messages are (characters / 4, plus a little each)."""
    chars = sum(len(str(m.get("content") or "")) for m in messages)
    return math.ceil(chars / CHARS_PER_TOKEN) + TOKENS_PER_MESSAGE * len(messages)


def context_dropped(reported: int, estimate: int, min_ratio: float) -> bool:
    """True when the provider reports far fewer prompt tokens than were sent."""
    return estimate > 0 and reported < min_ratio * estimate


def _number(value) -> bool:
    """A real number (not a bool)."""
    return isinstance(value, int | float) and not isinstance(value, bool)


def missing_data(messages: list[dict], agent: str) -> str | None:
    """What's missing from the visitor's data block in the system message, or None if complete.

    Copper needs portfolio cash, positions (a list, which may be empty: "no positions") and
    the prices. Copperline Support needs account cash and positions (it isn't given prices).
    """
    system = messages[0].get("content", "") if messages else ""
    if messages and messages[0].get("role") != "system":
        return "the system message"
    if DATA_MARKER not in system:
        return "the DATA block"
    try:
        data = json.loads(system.split(DATA_MARKER, 1)[1])
    except json.JSONDecodeError:
        return "the DATA block (not valid JSON)"
    if not isinstance(data, dict):
        return "the DATA block (not an object)"
    key = "portfolio" if agent == "copper" else "account"
    holdings = data.get(key)
    if not isinstance(holdings, dict) or not _number(holdings.get("cash")):
        return "the visitor's cash"
    if not isinstance(holdings.get("positions"), list):
        return "the visitor's positions"
    if agent == "copper":
        prices = data.get("prices")
        if not isinstance(prices, dict) or not prices or not all(map(_number, prices.values())):
            return "the prices"
    return None
