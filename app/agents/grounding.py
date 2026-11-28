"""The grounding check: every $ and % figure in a reply must match the data Copper was given.

A figure matches a number in the data when one is a rounding of the other ("39%" for 38.6,
"$10,350" for 10350.00); signs are ignored, since replies say "up" or "down" in words. Numbers
on the order cards (built by the server) and figures the visitor typed count as given.
"""

import re
from dataclasses import dataclass

WITHHELD = "(figure withheld)"

_MINUS = "-+−–"
_DOLLAR = re.compile(
    rf"(?:[{_MINUS}]\s?)?\$\s?[{_MINUS}]?(?P<n>\d{{1,3}}(?:,\d{{3}})+|\d+)(?P<f>\.\d+)?"
)
_PERCENT = re.compile(
    rf"(?:[{_MINUS}])?(?<![\d.,])(?P<n>\d{{1,3}}(?:,\d{{3}})+|\d+)(?P<f>\.\d+)?\s?(?:%|percent\b)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Figure:
    """A $ or % figure found in a reply, with how it was written."""

    kind: str  # "$" or "%"
    value: float
    decimals: int
    start: int
    end: int
    text: str


def figures(text: str) -> list[Figure]:
    """Every $ and % figure in a text."""
    found = []
    for kind, pattern in (("$", _DOLLAR), ("%", _PERCENT)):
        for m in pattern.finditer(text):
            frac = m.group("f") or ""
            number = float(m.group("n").replace(",", "") + frac)
            decimals = len(frac) - 1 if frac else 0
            found.append(Figure(kind, number, decimals, m.start(), m.end(), m.group(0).strip()))
    return sorted(found, key=lambda f: f.start)


def numbers_in(data) -> list[float]:
    """Every number in a nested structure of dicts and lists."""
    if isinstance(data, bool) or data is None:
        return []
    if isinstance(data, int | float):
        return [abs(float(data))]
    if isinstance(data, dict):
        return [n for v in data.values() for n in numbers_in(v)]
    if isinstance(data, list | tuple):
        return [n for v in data for n in numbers_in(v)]
    return []


def numbers_typed(message: str) -> list[float]:
    """Plain numbers in the visitor's own message ("Buy $500 of NVDA" gives 500)."""
    return [float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", message or "")]


def supported(figure: Figure, known: list[float]) -> bool:
    """True if a figure matches one of the given numbers, allowing rounding."""
    tolerance = 0.5 * 10**-figure.decimals + 1e-9
    return any(abs(figure.value - n) <= tolerance for n in known)


def unsupported(reply: str, given) -> list[Figure]:
    """Figures in the reply that match no number in `given`."""
    known = numbers_in(given)
    return [f for f in figures(reply) if not supported(f, known)]


def withhold(reply: str, bad: list[Figure]) -> str:
    """Replace each unsupported figure with "(figure withheld)"."""
    for figure in sorted(bad, key=lambda f: f.start, reverse=True):
        start = figure.start
        # Keep the leading space if the match started with one ("- $5" stays readable).
        while start < figure.end and reply[start].isspace():
            start += 1
        reply = reply[:start] + WITHHELD + reply[figure.end :]
    return reply
