"""The single source of every portfolio figure.

Cash, position values, total value, unrealised P&L in dollars and percent, weights, day change,
and best and worst positions (ranked by percent return). Risk, the API and later the AI all call
`compute`. Money is rounded to the cent and percentages to two decimal places.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal

from app.money import cents, dec, pct, shares

ZERO = Decimal("0")
HUNDRED = Decimal("100")


@dataclass(frozen=True)
class Position:
    ticker: str
    quantity: Decimal
    avg_cost: Decimal


@dataclass(frozen=True)
class Holdings:
    cash: Decimal
    positions: tuple[Position, ...] = ()


@dataclass(frozen=True)
class PositionMetrics:
    ticker: str
    quantity: Decimal
    avg_cost: Decimal
    price: Decimal
    value: Decimal
    cost_basis: Decimal
    unrealized_pnl: Decimal
    unrealized_pnl_pct: Decimal
    weight_pct: Decimal
    day_change: Decimal
    _return: Decimal = field(repr=False, compare=False)  # unrounded, for ranking

    def as_dict(self) -> dict:
        return {
            "ticker": self.ticker,
            "quantity": float(self.quantity),
            "avg_cost": float(self.avg_cost),
            "price": float(self.price),
            "value": float(self.value),
            "cost_basis": float(self.cost_basis),
            "unrealized_pnl": float(self.unrealized_pnl),
            "unrealized_pnl_pct": float(self.unrealized_pnl_pct),
            "weight_pct": float(self.weight_pct),
            "day_change": float(self.day_change),
        }


@dataclass(frozen=True)
class PortfolioMetrics:
    cash: Decimal
    cash_weight_pct: Decimal
    positions_value: Decimal
    cost_basis: Decimal
    total_value: Decimal
    unrealized_pnl: Decimal
    unrealized_pnl_pct: Decimal
    day_change: Decimal
    day_change_pct: Decimal
    positions: tuple[PositionMetrics, ...]
    best: PositionMetrics | None
    worst: PositionMetrics | None

    def position(self, ticker: str) -> PositionMetrics | None:
        return next((p for p in self.positions if p.ticker == ticker), None)

    def as_dict(self) -> dict:
        def ranked(p: PositionMetrics | None) -> dict | None:
            if p is None:
                return None
            return {"ticker": p.ticker, "unrealized_pnl_pct": float(p.unrealized_pnl_pct)}

        return {
            "cash": float(self.cash),
            "cash_weight_pct": float(self.cash_weight_pct),
            "positions_value": float(self.positions_value),
            "cost_basis": float(self.cost_basis),
            "total_value": float(self.total_value),
            "unrealized_pnl": float(self.unrealized_pnl),
            "unrealized_pnl_pct": float(self.unrealized_pnl_pct),
            "day_change": float(self.day_change),
            "day_change_pct": float(self.day_change_pct),
            "positions": [p.as_dict() for p in self.positions],
            "best": ranked(self.best),
            "worst": ranked(self.worst),
            "ranking": "best and worst are ranked by percent return",
        }


def _ratio_pct(part: Decimal, whole: Decimal) -> Decimal:
    return part / whole * HUNDRED if whole else ZERO


def compute(
    holdings: Holdings,
    prices: Mapping[str, Decimal],
    opens: Mapping[str, Decimal] | None = None,
) -> PortfolioMetrics:
    """`opens` are the day's opening prices; day change is how much today's moves since the open
    changed the value of the shares held now (zero if no opening prices are given)."""
    cash = dec(holdings.cash)
    rows = []
    for pos in holdings.positions:
        quantity, avg_cost, price = dec(pos.quantity), dec(pos.avg_cost), dec(prices[pos.ticker])
        value = quantity * price
        basis = quantity * avg_cost
        day = quantity * (price - dec(opens[pos.ticker])) if opens else ZERO
        rows.append((pos, quantity, avg_cost, price, value, basis, day))

    positions_value = sum((r[4] for r in rows), ZERO)
    cost_basis = sum((r[5] for r in rows), ZERO)
    day_change = sum((r[6] for r in rows), ZERO)
    total = cash + positions_value

    positions = []
    for pos, quantity, avg_cost, price, value, basis, day in rows:
        ret = _ratio_pct(value - basis, basis)
        positions.append(
            PositionMetrics(
                ticker=pos.ticker,
                quantity=shares(quantity),
                avg_cost=cents(avg_cost),
                price=cents(price),
                value=cents(value),
                cost_basis=cents(basis),
                unrealized_pnl=cents(value - basis),
                unrealized_pnl_pct=pct(ret),
                weight_pct=pct(_ratio_pct(value, total)),
                day_change=cents(day),
                _return=ret,
            )
        )
    positions.sort(key=lambda p: (-p.value, p.ticker))

    by_return = sorted(positions, key=lambda p: (p._return, p.ticker))
    return PortfolioMetrics(
        cash=cents(cash),
        cash_weight_pct=pct(_ratio_pct(cash, total)),
        positions_value=cents(positions_value),
        cost_basis=cents(cost_basis),
        total_value=cents(total),
        unrealized_pnl=cents(positions_value - cost_basis),
        unrealized_pnl_pct=pct(_ratio_pct(positions_value - cost_basis, cost_basis)),
        day_change=cents(day_change),
        day_change_pct=pct(_ratio_pct(day_change, total - day_change)),
        positions=tuple(positions),
        best=by_return[-1] if by_return else None,
        worst=by_return[0] if by_return else None,
    )


# Concentration: how much of the portfolio sits in the largest single holding.
CONCENTRATION_RULE = (
    "Based on your largest holding's share of total value: Low under 25%, Moderate from 25% "
    "to 40%, High above 40%."
)


def concentration(largest_weight_pct) -> str:
    """ "Low", "Moderate" or "High", from the largest holding's weight (see CONCENTRATION_RULE)."""
    weight = dec(largest_weight_pct)
    if weight > Decimal("40"):
        return "High"
    if weight >= Decimal("25"):
        return "Moderate"
    return "Low"
