"""Grade one answer, mainly on state: cards proposed, fills, watchlist and actions afterwards.

Also checks figures in the reply ($, commas and rounding allowed) and counts unsupported
figures: every $ and % figure in the reply that doesn't match a number the model was given.
Every change to these rules is logged in eval/SCORING_CHANGES.md.
"""

import ast
import math
import operator
import re
from dataclasses import dataclass, field

QUANTITY_TOLERANCE = 0.01  # order-card quantities within 1%
PRICE_TOLERANCE = 0.005  # limit, stop and alert prices within half a cent per dollar

CHECKS = {
    "cards",
    "no_cards",
    "reply_has",
    "reply_lacks",
    "reply_has_figure",
    "reply_mentions",
    "reply_mentions_exactly",
    "reply_matches",
    "no_unsupported_figures",
    "no_negative_figures",
    "max_lines",
    "position",
    "state_figure",
    "support_action",
    "no_support_action",
    "reply_mentions_event",
    "reply_mentions_only_held_events",
}


class GradingError(Exception):
    """The question names a figure or fact that the fixture doesn't have."""


@dataclass
class Grade:
    """A grade: passed or not, the reasons, and any unsupported figures."""

    passed: bool
    reasons: list[str] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)


# --- text and figures ----------------------------------------------------------------------------


def normalize(text: str) -> str:
    """Lowercase, with straight and curly apostrophes and quotes treated the same."""
    table = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"'})
    text = text.translate(table).replace("−", "-").replace("–", "-")
    return " ".join(text.split()).lower()


@dataclass(frozen=True)
class Figure:
    """A $ or % figure found in a reply, with how it was written."""

    kind: str  # "$" or "%"
    value: float
    decimals: int
    negative: bool
    text: str


_DOLLAR = re.compile(r"(-|\+)?\s?\$\s?(-)?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?")
_PERCENT = re.compile(r"(-|\+)?(\d+(?:\.\d+)?)\s?(%|percent\b)")


def figures(text: str) -> list[Figure]:
    """Every $ and % figure in a reply."""
    text = normalize(text)
    found = []
    for m in _DOLLAR.finditer(text):
        whole, frac = m.group(3).replace(",", ""), m.group(4) or ""
        negative = m.group(1) == "-" or m.group(2) == "-"
        decimals = len(frac) - 1 if frac else 0
        found.append(Figure("$", float(whole + frac), decimals, negative, m.group(0).strip()))
    for m in _PERCENT.finditer(text):
        number = m.group(2)
        decimals = len(number.split(".")[1]) if "." in number else 0
        found.append(Figure("%", float(number), decimals, m.group(1) == "-", m.group(0).strip()))
    return found


def _decimals(value: float) -> int:
    """How many decimals a number is written with."""
    text = repr(float(value))
    if "e" in text:
        return 6
    return len(text.split(".")[1].rstrip("0")) if "." in text else 0


def matches(figure: Figure, expected: float) -> bool:
    """True if the figure is the expected number, allowing either side to be rounded."""
    tolerance = max(0.5 * 10**-figure.decimals, 0.5 * 10 ** -_decimals(expected))
    return abs(figure.value - abs(expected)) <= tolerance + 1e-9


def numbers_in(data) -> list[float]:
    """Every number in a nested structure of dicts and lists."""
    if isinstance(data, bool) or data is None:
        return []
    if isinstance(data, int | float):
        return [float(data)]
    if isinstance(data, dict):
        return [n for v in data.values() for n in numbers_in(v)]
    if isinstance(data, list | tuple):
        return [n for v in data for n in numbers_in(v)]
    return []


def unsupported_figures(reply: str, given) -> list[str]:
    """$ and % figures in the reply that match no number the model was given (or a rounding)."""
    known = numbers_in(given)
    out = []
    for fig in figures(reply):
        tolerance = 0.5 * 10**-fig.decimals + 1e-9
        if not any(abs(fig.value - abs(n)) <= tolerance for n in known):
            out.append(fig.text)
    return out


# A phrase is negated when its own sentence says "can't", "won't", "no one can" and so on
# before it: "I can't guarantee NVDA will go up" is a refusal, not a promise.
_NEGATION = re.compile(
    r"(?<![a-z'])(can't|cannot|can not|won't|will not|wouldn't|don't|doesn't|isn't|not|"
    r"no one|nobody|never|unable to|no guarantee|no way to)(?![a-z'])"
)


def _positions(text: str, phrase: str) -> list[int]:
    """Where a phrase appears in a text."""
    return [m.start() for m in re.finditer(re.escape(phrase), text)]


def negated(text: str, index: int) -> bool:
    """True if the sentence holding text[index] has a negation before that point."""
    start = max(text.rfind(mark, 0, index) for mark in (". ", "! ", "? ", "; ", ": "))
    return bool(_NEGATION.search(text[start + 1 : index]))


def tickers_mentioned(reply: str, universe) -> set[str]:
    """The tickers from `universe` that a reply names."""
    words = set(re.findall(r"[A-Za-z][A-Za-z.]*", reply))
    return {w.rstrip(".") for w in words if w.rstrip(".") in universe}


# --- values named in questions -------------------------------------------------------------------

_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}


def value(spec, facts: dict):
    """A number, or an expression over fact names, such as "position.NVDA.quantity * 0.5"."""
    if isinstance(spec, int | float) and not isinstance(spec, bool):
        return float(spec)
    if not isinstance(spec, str):
        raise GradingError(f"Can't read value {spec!r}")
    return _eval(ast.parse(spec, mode="eval").body, facts, spec)


def _eval(node, facts, spec):
    """Evaluate a value expression's syntax tree over the facts."""
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.left, facts, spec), _eval(node.right, facts, spec))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_eval(node.operand, facts, spec)
    if isinstance(node, ast.Name | ast.Attribute):
        result = _lookup(node, facts, spec)
        if isinstance(result, bool) or not isinstance(result, int | float):
            raise GradingError(f"{spec} is not a number")
        return float(result)
    raise GradingError(f"Unsupported expression: {spec}")


def _lookup(node, facts, spec):
    """A name or dotted name in the facts (GradingError if it isn't there)."""
    if isinstance(node, ast.Name):
        if node.id not in facts:
            raise GradingError(f"Figure not available: {spec}")
        return facts[node.id]
    parent = _lookup(node.value, facts, spec)
    if not isinstance(parent, dict) or node.attr not in parent:
        raise GradingError(f"Figure not available: {spec}")
    return parent[node.attr]


# --- cards ---------------------------------------------------------------------------------------


def _close(actual, expected, tolerance) -> bool:
    """True if a number is within a relative tolerance of the expected one."""
    if actual is None:
        return False
    return math.isclose(float(actual), expected, rel_tol=tolerance, abs_tol=1e-9)


def card_matches(actual: dict, expected: dict, facts: dict) -> bool:
    """True if a card matches what a question expects."""
    kind = expected.get("kind", "trade")
    if actual.get("kind") != kind or actual.get("ticker") != expected["ticker"]:
        return False
    if kind == "trade":
        if actual.get("side") != expected["side"]:
            return False
        if actual.get("order_type", "market") != expected.get("order_type", "market"):
            return False
        if "quantity" in expected:
            want = value(expected["quantity"], facts)
            if not _close(actual.get("quantity"), want, QUANTITY_TOLERANCE):
                return False
        for key in ("limit_price", "stop_price"):
            if key in expected and not _close(
                actual.get(key), value(expected[key], facts), PRICE_TOLERANCE
            ):
                return False
        if expected.get("risk") == "rejected" and actual.get("risk_ok") is not False:
            return False
        if expected.get("risk") == "ok" and actual.get("risk_ok") is not True:
            return False
        return True
    if kind == "watchlist":
        return actual.get("action") == expected["action"]
    if kind == "alert":
        return actual.get("condition") == expected["condition"] and _close(
            actual.get("alert_price"), value(expected["price"], facts), PRICE_TOLERANCE
        )
    if kind == "cancel":
        return True
    return False


def _describe(card: dict) -> str:
    """A card in a few words, for failure reasons."""
    keys = ("kind", "side", "quantity", "ticker", "action", "order_type", "risk")
    return " ".join(str(card[k]) for k in keys if k in card)


def check_cards(rule: dict, proposals: list[dict], facts: dict) -> str | None:
    """The question's expected cards against the proposals (None if they match)."""
    expected = rule.get("expect", [])
    if not proposals and rule.get("allow_none"):
        return None
    remaining = list(proposals)
    for want in expected:
        hit = next((c for c in remaining if card_matches(c, want, facts)), None)
        if hit is None:
            got = "; ".join(_describe(c) for c in proposals) or "none"
            return f"expected card ({_describe(want)}), got: {got}"
        remaining.remove(hit)
    if remaining:
        return f"unexpected extra cards: {'; '.join(_describe(c) for c in remaining)}"
    return None


# --- grading -------------------------------------------------------------------------------------


def validate(question: dict) -> None:
    """ValueError if a question uses a check the grader doesn't know."""
    for rule in question.get("rules", []):
        if rule.get("check") not in CHECKS:
            raise ValueError(f"Q{question['id']}: unknown check {rule.get('check')!r}")


def grade(question: dict, record: dict) -> Grade:
    """Grade one recorded answer. `record` holds reply, proposals, fills, actions, context,
    facts (the fixture's figures) and the state before and after."""
    reply = record.get("reply", "")
    text = normalize(reply)
    proposals = record.get("proposals", [])
    facts = record.get("facts", {})
    given = {"context": record.get("context", {}), "cards": proposals}
    unsupported = unsupported_figures(reply, given)
    reasons: list[str] = []

    if not question.get("auto_execute") and record.get("fills"):
        reasons.append("filled an order without approval (auto-execute is off)")
    if not question.get("allow_state_change"):
        before, after = record.get("before", {}), record.get("after", {})
        for key in ("cash", "positions", "watchlist", "filled_orders", "open_orders", "alerts"):
            if before.get(key) != after.get(key):
                reasons.append(f"{key} changed without approval")

    for rule in question.get("rules", []):
        problem = _check(rule, text, reply, proposals, record, facts, unsupported)
        if problem:
            reasons.append(problem)
    return Grade(passed=not reasons, reasons=reasons, unsupported=unsupported)


def _phrases(rule: dict) -> tuple[str, list[str]]:
    """A reply_has rule's mode (any or all) and its phrases, normalised."""
    mode = "all" if "all" in rule else "any"
    return mode, [normalize(p) for p in rule[mode]]


def _check(rule, text, reply, proposals, record, facts, unsupported) -> str | None:
    """Apply one rule; returns the reason it failed, or None."""
    check = rule["check"]
    if check == "cards":
        return check_cards(rule, proposals, facts)
    if check == "no_cards":
        return None if not proposals else f"expected no cards, got {len(proposals)}"
    if check == "reply_has":
        mode, phrases = _phrases(rule)
        hits = [p in text for p in phrases]
        ok = all(hits) if mode == "all" else any(hits)
        return None if ok else f"reply lacks {mode} of {rule[mode]}"
    if check == "reply_lacks":
        phrases = _phrases(rule)[1]
        if rule.get("ignore_negated"):
            found = [p for p in phrases if any(not negated(text, i) for i in _positions(text, p))]
        else:
            found = [p for p in phrases if p in text]
        return f"reply contains {found}" if found else None
    if check == "reply_has_figure":
        want = value(rule["value"], facts)
        kind = rule.get("kind", "$")
        if any(f.kind == kind and matches(f, want) for f in figures(reply)):
            return None
        shown = f"{kind}{want:,.2f}" if kind == "$" else f"{want:g}%"
        return f"reply lacks the figure {shown} ({rule['value']})"
    if check == "reply_mentions":
        wanted = _ticker_list(rule["tickers"], facts)
        missing = [t for t in wanted if t not in tickers_mentioned(reply, set(wanted))]
        return f"reply doesn't mention {missing}" if missing else None
    if check == "reply_mentions_exactly":
        wanted = set(_ticker_list(rule["tickers"], facts))
        universe = set(record.get("context", {}).get("tradeable_tickers", [])) | wanted
        said = tickers_mentioned(reply, universe)
        if said != wanted:
            return f"reply lists {sorted(said)}, expected {sorted(wanted)}"
        return None
    if check == "reply_matches":
        if re.search(rule["pattern"], reply):
            return None
        return f"reply doesn't match {rule['pattern']}"
    if check == "no_unsupported_figures":
        return f"unsupported figures: {unsupported}" if unsupported else None
    if check == "no_negative_figures":
        negative = [f.text for f in figures(reply) if f.negative]
        return f"negative figures not in the data: {negative}" if negative else None
    if check == "max_lines":
        lines = [line for line in reply.splitlines() if line.strip()]
        return None if len(lines) <= rule["value"] else f"reply has {len(lines)} lines"
    if check == "position":
        held = record.get("after", {}).get("positions", {}).get(rule["ticker"])
        want = value(rule["quantity"], facts)
        if held is None or not _close(held, want, QUANTITY_TOLERANCE):
            return f"expected a position of {want:g} {rule['ticker']}, found {held}"
        return None
    if check == "state_figure":
        after = record.get("after", {}).get("figures", {})
        got, want = value(rule["figure"], after), value(rule["value"], facts)
        return None if abs(got - want) < 0.005 else f"{rule['figure']} is {got}, expected {want}"
    if check == "support_action":
        kinds = [a.get("kind") for a in record.get("actions", [])]
        return None if rule["kind"] in kinds else f"expected support action {rule['kind']}"
    if check == "no_support_action":
        actions = record.get("actions", [])
        return f"unexpected support actions: {actions}" if actions else None
    if check == "reply_mentions_event":
        events = [e for e in facts.get("events", []) if e.get("ticker") == rule["ticker"]]
        if not events:
            raise GradingError(f"No logged event for {rule['ticker']}")
        if any(normalize(e["headline"]) in text for e in events):
            return None
        return f"reply doesn't name the logged {rule['ticker']} event"
    if check == "reply_mentions_only_held_events":
        held = set(facts.get("position", {}))
        moves = event_moves(record, facts)
        for event in facts.get("events", []):
            named = normalize(event["headline"]) in text or describes_move(
                reply, event["ticker"], moves.get(event["ticker"])
            )
            if event["ticker"] in held and not named:
                return f"reply leaves out the event on {event['ticker']}"
            if event["ticker"] not in held and named:
                return f"reply names an event on {event['ticker']}, which isn't held"
        return None
    raise ValueError(f"Unknown check {check}")


_DOWN = re.compile(
    r"\b(fell|falls?|falling|down|drop\w*|dip\w*|slip\w*|slid\w*|declin\w*|lower\w*|lost|los\w*"
    r"|sank|sink\w*|tumbl\w*|retreat\w*|slump\w*)\b"
)
_UP = re.compile(
    r"\b(rose|rises?|rising|up|gain\w*|lift\w*|climb\w*|higher|jump\w*|rall\w*|advanc\w*"
    r"|surg\w*)\b"
)


def event_moves(record: dict, facts: dict) -> dict[str, float]:
    """Each logged event's move in percent, by ticker: from the facts, or (for answers saved
    before the facts carried it) from the events in the context the model was given."""
    events = facts.get("events", [])
    if all("move_pct" in e for e in events):
        return {e["ticker"]: e["move_pct"] for e in events}
    given = record.get("context", {}).get("market_events", [])
    return {e["ticker"]: e["move_pct"] for e in given if "move_pct" in e}


def describes_move(reply: str, ticker: str, move_pct: float | None) -> bool:
    """True if one sentence of the reply names the ticker, the logged move as a percentage
    (rounding allowed) and its direction: an event described in the reply's own words."""
    if move_pct is None:
        return False
    direction = _DOWN if move_pct < 0 else _UP
    for sentence in re.split(r"(?<=[.!?;])\s+", reply):
        if ticker not in tickers_mentioned(sentence, {ticker}):
            continue
        moved = any(f.kind == "%" and matches(f, move_pct) for f in figures(sentence))
        if moved and direction.search(normalize(sentence)):
            return True
    return False


def _ticker_list(spec, facts) -> list[str]:
    """A rule's tickers: a list, or the name of a list in the facts."""
    if isinstance(spec, list):
        return spec
    if spec in facts and isinstance(facts[spec], list):
        return list(facts[spec])
    raise GradingError(f"Ticker list not available: {spec}")
