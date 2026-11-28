"""Shapes shared by both agents: turns, proposals (order cards), actions, call records, results."""

from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class Turn:
    """One message in a conversation, as the agents see their history."""

    role: str  # "user" or "assistant"
    content: str
    # On an assistant turn: the trade it offered ("Want me to set that up?"), as data, so a
    # following "yes, do it" refers to it: {ticker, side, size_by, size}.
    suggestion: dict | None = None


def as_turns(history: Iterable[Turn | Mapping] | None) -> list[Turn]:
    """History as Turn objects, whether given as Turns or as dicts."""
    turns = []
    for item in history or ():
        if isinstance(item, Turn):
            turns.append(item)
        else:
            suggestion = item.get("suggestion")
            turns.append(
                Turn(
                    str(item["role"]),
                    str(item["content"]),
                    dict(suggestion) if isinstance(suggestion, Mapping) else None,
                )
            )
    return turns


def last_suggestion(history: list[Turn]) -> dict | None:
    """The trade the previous assistant turn offered, if it offered one."""
    last = next((t for t in reversed(history) if t.role == "assistant"), None)
    return last.suggestion if last else None


@dataclass
class Proposal:
    """An order card. Nothing changes until the visitor approves it."""

    kind: str  # "trade", "watchlist", "alert" or "cancel"
    ticker: str
    side: str | None = None  # trade: "buy" or "sell"
    quantity: float | None = None
    amount: float | None = None  # trade by dollar amount, if given that way
    order_type: str = "market"
    limit_price: float | None = None
    stop_price: float | None = None
    action: str | None = None  # watchlist: "add" or "remove"
    condition: str | None = None  # alert: "above" or "below"
    alert_price: float | None = None
    order_id: int | None = None  # cancel
    estimated_price: float | None = None
    estimated_total: float | None = None
    risk_ok: bool | None = None
    risk_reason: str | None = None
    name: str | None = None  # the company name, for the card
    status: str = "proposed"  # "proposed", "approved", "declined" or "failed"
    auto_executed: bool | None = None  # filled by auto-execute, within its caps
    fill: dict | None = None
    note: str | None = None  # why auto-execute left it for approval, or why it failed
    derived: str | None = None  # a figure the server worked out for the card (a stop from a %)

    def as_dict(self) -> dict:
        """The card as JSON, leaving out fields that don't apply."""
        return {k: v for k, v in asdict(self).items() if v is not None}


@dataclass
class SupportAction:
    """Something Copperline Support did: a case, a callback or a handoff."""

    kind: str  # "case_created", "callback_requested" or "handoff"
    detail: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        """The action as JSON: its kind plus its details."""
        return {"kind": self.kind, **self.detail}


@dataclass
class CallRecord:
    """One model call (or one stub run): what served it, what it used, how long it took."""

    model: str
    provider: str
    prompt_tokens: int = 0
    prompt_tokens_estimate: int = 0  # what was sent, estimated (the context-dropped check)
    completion_tokens: int = 0
    cost_usd: float = 0.0
    seconds: float = 0.0
    error: str | None = None

    def as_dict(self) -> dict:
        """The call record as JSON."""
        return asdict(self)


@dataclass
class AgentResult:
    """One answer from an agent: the reply, what it proposed or did, and the audit."""

    reply: str
    proposals: list[Proposal] = field(default_factory=list)
    fills: list[dict] = field(default_factory=list)  # auto-execute fills only
    actions: list[SupportAction] = field(default_factory=list)
    context: dict = field(default_factory=dict)  # everything the model was given
    calls: list[CallRecord] = field(default_factory=list)
    # The audit: each check and its result, what the model proposed, proposals the server
    # refused, figures withheld by the grounding check, and why the fallback ran (if it did).
    checks: list[dict] = field(default_factory=list)
    model_proposals: list[dict] = field(default_factory=list)
    refused: list[dict] = field(default_factory=list)
    withheld: list[str] = field(default_factory=list)
    fallback: str | None = None
    auto_execute: bool = False
    suggestion: dict | None = None  # the trade this reply offers, stored for the next turn
    # The SHA-256 of the full assembled prompt (first call) and the prompt version; None when
    # no prompt was assembled (scripted answers, demo-saver mode, no key).
    prompt_hash: str | None = None
    prompt_version: str | None = None

    def as_dict(self) -> dict:
        """The whole result as JSON (stored for the audit and graded by the evaluation)."""
        return {
            "prompt_hash": self.prompt_hash,
            "prompt_version": self.prompt_version,
            "suggestion": self.suggestion,
            "reply": self.reply,
            "proposals": [p.as_dict() for p in self.proposals],
            "fills": list(self.fills),
            "actions": [a.as_dict() for a in self.actions],
            "context": self.context,
            "calls": [c.as_dict() for c in self.calls],
            "checks": list(self.checks),
            "model_proposals": list(self.model_proposals),
            "refused": list(self.refused),
            "withheld": list(self.withheld),
            "fallback": self.fallback,
            "auto_execute": self.auto_execute,
        }


class ProviderError(Exception):
    """The AI provider refused or failed the call. The evaluation counts it as an error."""
