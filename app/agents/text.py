"""Text helpers for the scripted stubs: clean input and find tickers in plain words."""

import re

from app.tickers import TICKERS

# Everyday words visitors use for tickers (the ticker list holds the full company names).
ALIASES = {
    "apple": "AAPL",
    "nvidia": "NVDA",
    "tesla": "TSLA",
    "microsoft": "MSFT",
    "amazon": "AMZN",
    "netflix": "NFLX",
    "disney": "DIS",
    "ford": "F",
    "paypal": "PYPL",
    "google": "GOOGL",
    "alphabet": "GOOGL",
    "meta": "META",
    "facebook": "META",
    "jpmorgan": "JPM",
}
# Lowercase words that are also tickers but usually mean something else.
_NOT_TICKERS = {"cost", "all", "any", "buy"}

_WORD = re.compile(r"[A-Za-z][A-Za-z.]*")


_ODD_HYPHENS = str.maketrans({"‐": "-", "‑": "-", "‒": "-", "­": ""})


def tidy_hyphens(text: str) -> str:
    """Plain hyphens in a reply: models sometimes write "555‑0188" with a non-breaking
    hyphen, which looks the same but isn't the support line to a copy, a search or a check."""
    return text.translate(_ODD_HYPHENS)


def clean(text: str) -> str:
    """Straighten curly quotes and dashes and collapse whitespace."""
    table = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"'})
    text = text.translate(table).replace("−", "-").replace("–", "-")
    return " ".join(text.split())


def resolve_word(word: str) -> str | None:
    """A word as a ticker: the symbol itself or a common name ("apple" is AAPL)."""
    word = word.rstrip(".")
    if not word:
        return None
    lower = word.lower()
    if lower in ALIASES:
        return ALIASES[lower]
    upper = word.upper()
    if upper not in TICKERS:
        return None
    if word.isupper() or (len(word) >= 3 and lower not in _NOT_TICKERS):
        return upper
    return None


def find_tickers(text: str) -> list[str]:
    """The tradeable tickers a message names, in order, without repeats."""
    found: list[str] = []
    for match in _WORD.finditer(text):
        symbol = resolve_word(match.group())
        if symbol and symbol not in found:
            found.append(symbol)
    return found


def has(text: str, pattern: str) -> bool:
    """True if the regex pattern appears in the text (case-insensitive)."""
    return re.search(pattern, text, re.IGNORECASE) is not None
