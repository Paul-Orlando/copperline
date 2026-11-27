"""Decimal helpers: money to the cent, shares to 4 decimal places, percentages to 2 places."""

from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")
SHARE_STEP = Decimal("0.0001")
PCT_STEP = Decimal("0.01")


def dec(value) -> Decimal:
    """Convert a number from SQLite, JSON or code to Decimal without float noise."""
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def cents(value) -> Decimal:
    return dec(value).quantize(CENT, rounding=ROUND_HALF_UP)


def shares(value) -> Decimal:
    return dec(value).quantize(SHARE_STEP, rounding=ROUND_HALF_UP)


def pct(value) -> Decimal:
    return dec(value).quantize(PCT_STEP, rounding=ROUND_HALF_UP)


def fmt_money(value) -> str:
    return f"${cents(value):,.2f}"


def fmt_shares(value) -> str:
    text = f"{shares(value):f}".rstrip("0").rstrip(".")
    return text or "0"
