"""Risk: every check that must pass before an order fills. Each rejection has a plain reason."""

from collections.abc import Mapping
from dataclasses import replace
from decimal import Decimal

from app import metrics
from app.metrics import Holdings, Position
from app.money import cents, fmt_money, fmt_shares
from app.tickers import TICKERS, unknown_ticker_message

POSITION_LIMIT_PCT = Decimal("50")
MAX_SHARES = Decimal("1000000")
SIDES = ("buy", "sell")


def check_request(
    side: str, ticker: str, quantity: Decimal | None, amount: Decimal | None
) -> str | None:
    """Checks that need no prices or holdings. Returns a reason, or None if it passes."""
    if side not in SIDES:
        return "Choose buy or sell."
    if ticker not in TICKERS:
        return unknown_ticker_message(ticker)
    if (quantity is None) == (amount is None):
        return "Give either a number of shares or a dollar amount, not both."
    given = quantity if quantity is not None else amount
    if given <= 0:
        return "The quantity must be above zero."
    return None


def check_fill(
    side: str,
    ticker: str,
    quantity: Decimal,
    price: Decimal,
    holdings: Holdings,
    prices: Mapping[str, Decimal],
) -> str | None:
    """Checks cash, shares, size and the position limit. Returns a reason, or None."""
    if ticker not in TICKERS:
        return unknown_ticker_message(ticker)
    if quantity <= 0:
        return "The quantity must be above zero (the smallest order is 0.0001 shares)."
    if quantity > MAX_SHARES:
        return "That quantity is too large for one order."

    held = next((p for p in holdings.positions if p.ticker == ticker), None)
    held_qty = held.quantity if held else Decimal("0")
    cost = cents(quantity * price)

    if side == "sell":
        if held_qty == 0:
            return f"Not enough shares: you don't hold any {ticker}."
        if quantity > held_qty:
            return f"Not enough shares: you hold {fmt_shares(held_qty)} {ticker}."
        return None

    if cost > holdings.cash:
        return (
            f"Not enough cash: this order costs {fmt_money(cost)} "
            f"and you have {fmt_money(holdings.cash)}."
        )

    after = _after_buy(holdings, ticker, quantity, cost, held)
    weight = metrics.compute(after, prices).position(ticker).weight_pct
    if weight > POSITION_LIMIT_PCT:
        return (
            f"Over the position limit: {ticker} would be {weight}% of your portfolio, "
            f"and no single position can be above {POSITION_LIMIT_PCT}%."
        )
    return None


def _after_buy(
    holdings: Holdings, ticker: str, quantity: Decimal, cost: Decimal, held: Position | None
) -> Holdings:
    """The holdings as they would be after a buy (for the position-limit check)."""
    others = tuple(p for p in holdings.positions if p.ticker != ticker)
    if held:
        bought = replace(held, quantity=held.quantity + quantity)
    else:
        bought = Position(ticker, quantity, cost / quantity)
    return Holdings(cash=holdings.cash - cost, positions=(*others, bought))
