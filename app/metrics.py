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
    """A holding: shares and average cost."""

    ticker: str
    quantity: Decimal
    avg_cost: Decimal


@dataclass(frozen=True)
class Holdings:
    """A visitor's cash and positions."""

    cash: Decimal
    positions: tuple[Position, ...] = ()


@dataclass(frozen=True)
class PositionMetrics:
    """One position's figures at current prices."""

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
        """The position's figures as JSON."""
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
    """The whole portfolio's figures at current prices."""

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
        """One position's figures, or None if it isn't held."""
        return next((p for p in self.positions if p.ticker == ticker), None)

    def as_dict(self) -> dict:
        """The portfolio's figures as JSON."""

        def ranked(p: PositionMetrics | None) -> dict | None:
            """A best or worst position, briefly."""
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
    """part / whole as a percentage (zero if whole is zero)."""
    return part / whole * HUNDRED if whole else ZERO


@dataclass(frozen=True)
class TodaysTrades:
    """One ticker's fills since the day's opening prices: net shares bought (sales negative)
    and net cash spent (sale proceeds negative)."""

    shares: Decimal = ZERO
    cash: Decimal = ZERO


def _day_change(
    quantity: Decimal, price: Decimal, open_price: Decimal, today: TodaysTrades
) -> Decimal:
    """How much one ticker changed the portfolio's value today, as brokers count it: shares held
    at the open count from the opening price, shares bought today from their purchase price, and
    shares sold today up to their sale price. (Value now, less the value at the open, less the
    cash put in today.)"""
    held_at_open = quantity - today.shares
    return quantity * price - held_at_open * open_price - today.cash


def compute(
    holdings: Holdings,
    prices: Mapping[str, Decimal],
    opens: Mapping[str, Decimal] | None = None,
    today: Mapping[str, TodaysTrades] | None = None,
) -> PortfolioMetrics:
    """`opens` are the day's opening prices and `today` each ticker's trades since then. Day
    change is how much the portfolio's value changed today (zero if no opening prices are
    given): a position bought today counts from its purchase price, not the open."""
    cash = dec(holdings.cash)
    today = today or {}
    rows = []
    for pos in holdings.positions:
        quantity, avg_cost, price = dec(pos.quantity), dec(pos.avg_cost), dec(prices[pos.ticker])
        value = quantity * price
        basis = quantity * avg_cost
        day = ZERO
        if opens:
            trades = today.get(pos.ticker, TodaysTrades())
            day = _day_change(quantity, price, dec(opens[pos.ticker]), trades)
        rows.append((pos, quantity, avg_cost, price, value, basis, day))

    positions_value = sum((r[4] for r in rows), ZERO)
    cost_basis = sum((r[5] for r in rows), ZERO)
    day_change = sum((r[6] for r in rows), ZERO)
    if opens:
        # Tickers sold out today still moved today's value (from the open to the sale).
        held = {pos.ticker for pos in holdings.positions}
        for ticker, trades in today.items():
            if ticker not in held:
                day_change += _day_change(ZERO, ZERO, dec(opens[ticker]), trades)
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


# --- analytics: performance over time, closed trades, allocation ------------------------------
# The Analytics screen, Copper's analytics summary and the evaluation all use these, so every
# figure comes from here; the browser and the model only show them.


@dataclass(frozen=True)
class FillRecord:
    """A fill, as the value series replays it."""

    time: float  # unix seconds when it filled
    ticker: str
    side: str  # "buy" or "sell"
    quantity: Decimal
    cost: Decimal  # cash paid (buy) or received (sell)
    realized_pnl: Decimal | None  # sells only


def value_series(
    fills: list[FillRecord],
    start_cash: Decimal,
    minutes: list[int],
    price_at,
) -> list[tuple[int, Decimal]]:
    """Portfolio value at each minute: replay the fills from the starting cash, then value the
    shares held with that minute's simulated price (`price_at(ticker, minute)`)."""
    ordered = sorted(fills, key=lambda f: f.time)
    cash = dec(start_cash)
    held: dict[str, Decimal] = {}
    i = 0
    out = []
    for minute in minutes:
        while i < len(ordered) and ordered[i].time < minute + 60:
            fill = ordered[i]
            sign = 1 if fill.side == "buy" else -1
            cash -= sign * dec(fill.cost)
            held[fill.ticker] = held.get(fill.ticker, ZERO) + sign * dec(fill.quantity)
            i += 1
        shares_value = sum(
            (qty * dec(price_at(ticker, minute)) for ticker, qty in held.items() if qty), ZERO
        )
        out.append((minute, cents(cash + shares_value)))
    return out


def change_pct(start, end) -> Decimal:
    """The percentage change from `start` to `end` (zero if `start` is zero)."""
    start, end = dec(start), dec(end)
    return pct(_ratio_pct(end - start, start))


def max_drawdown_pct(values) -> Decimal:
    """The largest fall from a peak to a later low in a value series, as a percentage."""
    peak = None
    worst = ZERO
    for value in values:
        value = dec(value)
        if peak is None or value > peak:
            peak = value
        if peak > 0:
            worst = max(worst, (peak - value) / peak * HUNDRED)
    return pct(worst)


def trade_stats(realized: list[Decimal]) -> dict:
    """Closed trades (every sell, with its realised P&L): count, wins, losses, win rate and the
    average gain and loss. Figures are None when there's nothing to average."""
    realized = [dec(r) for r in realized]
    wins = [r for r in realized if r > 0]
    losses = [r for r in realized if r < 0]
    closed = len(realized)
    return {
        "closed_trades": closed,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_pct": float(pct(_ratio_pct(Decimal(len(wins)), Decimal(closed))))
        if closed
        else None,
        "average_gain": float(cents(sum(wins, ZERO) / len(wins))) if wins else None,
        "average_loss": float(cents(sum(losses, ZERO) / len(losses))) if losses else None,
        "realized_pnl": float(cents(sum(realized, ZERO))),
    }


def trades_per_day(count: int, first_time: float | None, now: float) -> float:
    """Fills per day since the first fill (a first day counts as a whole day)."""
    if not count or first_time is None:
        return 0.0
    days = max(Decimal("1"), dec(now - first_time) / Decimal("86400"))
    return float(pct(Decimal(count) / days))


def rate_pct(part: int, whole: int) -> float | None:
    """part / whole as a rounded percentage, or None if whole is zero."""
    return float(pct(_ratio_pct(Decimal(part), Decimal(whole)))) if whole else None


def allocation(portfolio: PortfolioMetrics, sectors: Mapping[str, str]) -> dict:
    """Weights by holding and by sector (with cash), and the concentration level with its rule."""
    total = portfolio.total_value
    holdings = [
        {"label": p.ticker, "value": float(p.value), "weight_pct": float(p.weight_pct)}
        for p in portfolio.positions
    ]
    sector_values: dict[str, Decimal] = {}
    for p in portfolio.positions:
        sector_values[sectors[p.ticker]] = sector_values.get(sectors[p.ticker], ZERO) + p.value
    by_sector = [
        {
            "label": name,
            "value": float(cents(value)),
            "weight_pct": float(pct(_ratio_pct(value, total))),
        }
        for name, value in sorted(sector_values.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    cash = {
        "label": "Cash",
        "value": float(portfolio.cash),
        "weight_pct": float(portfolio.cash_weight_pct),
    }
    largest = portfolio.positions[0] if portfolio.positions else None
    return {
        "by_holding": [*holdings, cash],
        "by_sector": [*by_sector, cash],
        "cash_weight_pct": float(portfolio.cash_weight_pct),
        "concentration": {
            "level": concentration(largest.weight_pct if largest else ZERO),
            "largest": largest.ticker if largest else None,
            "largest_weight_pct": float(largest.weight_pct) if largest else 0.0,
            "rule": CONCENTRATION_RULE,
        },
    }
