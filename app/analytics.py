"""My performance: the Analytics screen for one visitor, and the summary Copper is given.

This module only gathers data (the visitor's fills and cards, the market's simulated price
history) and passes it to the metrics module, which works out every figure. Every query filters
by user_id. The benchmark is VOO, simulated like every price here.
"""

import bisect
import csv
import io
import sqlite3
import time
from decimal import Decimal

from app import metrics, portfolio
from app.db import parse_iso
from app.market import Market
from app.metrics import FillRecord
from app.money import cents, dec
from app.portfolio import STARTING_CASH
from app.tickers import TICKERS
from app.trading import portfolio_metrics

BENCHMARK = "VOO"
BENCHMARK_LABEL = "Benchmark: VOO, simulated"
RANGES = {"1H": 60, "6H": 360, "1D": 1440, "All": None}  # minutes
MAX_POINTS = 240
TABLE_ROWS = 8
SOURCE_LABELS = {
    "you": "You",
    "copper": "Copper (approved)",
    "auto": "Copper (auto-executed)",
    "order": "Limit or stop order",
}
CSV_COLUMNS = (
    "time_utc",
    "ticker",
    "side",
    "shares",
    "price",
    "total",
    "realized_pnl",
    "source",
    "order_type",
)


def _epoch(stored: str) -> float:
    """A stored timestamp as unix seconds."""
    return parse_iso(stored).timestamp()


def _source(row: sqlite3.Row) -> str:
    """Where a fill came from: you, copper, auto, or order (a limit or stop)."""
    if (row["order_type"] or "market") != "market":
        return "order"
    return {"copper": "copper", "auto": "auto"}.get(row["source"], "you")


def _fills(conn: sqlite3.Connection, user_id: str) -> list[sqlite3.Row]:
    """This visitor's fills in time order."""
    return conn.execute(
        "SELECT id, ticker, side, quantity, price, cost, realized_pnl, order_type, source, "
        "COALESCE(updated_at, created_at) AS filled_at FROM orders "
        "WHERE user_id = ? AND status = 'filled' ORDER BY filled_at, id",
        (user_id,),
    ).fetchall()


def trade_rows(conn: sqlite3.Connection, user_id: str) -> list[dict]:
    """Every fill, newest first, with where it came from."""
    rows = []
    for r in reversed(_fills(conn, user_id)):
        source = _source(r)
        label = SOURCE_LABELS[source]
        if source == "order" and r["source"] in ("copper", "auto"):
            label += " (placed via Copper)"
        rows.append(
            {
                "id": r["id"],
                "time": r["filled_at"],
                "ticker": r["ticker"],
                "side": r["side"],
                "quantity": r["quantity"],
                "price": r["price"],
                "total": r["cost"],
                "realized_pnl": r["realized_pnl"],
                "order_type": r["order_type"] or "market",
                "source": source,
                "source_label": label,
                "by": "ai" if r["source"] in ("copper", "auto") else "you",
            }
        )
    return rows


class _Prices:
    """Simulated price of a ticker at a minute: that minute's close, or the latest before it."""

    def __init__(self, market: Market, tickers):
        """Load the simulated history of the tickers needed."""
        self.market = market
        self.series = {}
        for t in tickers:
            points = market.history(t)
            self.series[t] = ([m for m, _ in points], [p for _, p in points])

    def __call__(self, ticker: str, minute: int) -> Decimal:
        """The price at a minute (the latest close at or before it)."""
        times, values = self.series[ticker]
        i = bisect.bisect_right(times, minute) - 1
        return dec(values[i]) if i >= 0 else dec(values[0])


def _downsample(points: list, count: int) -> list:
    """About `count` evenly spaced points, always keeping the last."""
    if len(points) <= count:
        return points
    step = len(points) / count
    return [*[points[int(i * step)] for i in range(count - 1)], points[-1]]


def performance(
    conn: sqlite3.Connection, market: Market, user_id: str, range_key: str = "1D", now=None
) -> dict:
    """The value series against the benchmark, returns and drawdown for a range."""
    now = time.time() if now is None else now
    if range_key not in RANGES:
        range_key = "1D"
    pm = portfolio_metrics(conn, market, user_id)
    rows = _fills(conn, user_id)
    fills = [
        FillRecord(
            _epoch(r["filled_at"]),
            r["ticker"],
            r["side"],
            dec(r["quantity"]),
            dec(r["cost"]),
            None if r["realized_pnl"] is None else dec(r["realized_pnl"]),
        )
        for r in rows
    ]
    prices = _Prices(market, {BENCHMARK, *(f.ticker for f in fills)})
    minutes = prices.series[BENCHMARK][0]
    start = max(_epoch(portfolio.started_at(conn, user_id)), minutes[0])
    start_minute = int(start // 60) * 60
    since_start = [m for m in minutes if m >= start_minute] or [minutes[-1]]
    if start_minute > minutes[0]:
        # The portfolio began inside the price history: start the line at the $10,000.00 cash
        # the minute before, so trades in the first minute show as a change.
        since_start = [since_start[0] - 60, *since_start]
    series = metrics.value_series(fills, STARTING_CASH, since_start, prices)
    # The last point is now: exactly the total value on every other screen.
    series[-1] = (series[-1][0], pm.total_value)

    window = RANGES[range_key]
    if window is None:
        chosen = series
    else:
        chosen = [p for p in series if p[0] > since_start[-1] - window * 60] or series[-1:]
    bench_now = market.price(BENCHMARK)

    def bench_at(minute: int) -> Decimal:
        """The benchmark's price at a minute (the live price for the last point)."""
        return bench_now if minute == series[-1][0] else prices(BENCHMARK, minute)

    first_value, first_bench = chosen[0][1], bench_at(chosen[0][0])
    points = [
        {
            "time": m,
            "value": float(v),
            "return_pct": float(metrics.change_pct(first_value, v)),
            "benchmark_pct": float(metrics.change_pct(first_bench, bench_at(m))),
        }
        for m, v in chosen
    ]
    available = (since_start[-1] - since_start[0]) // 60 + 1
    return {
        "range": range_key,
        "ranges": [
            {"key": k, "available": v is None or available >= min(v, 2)} for k, v in RANGES.items()
        ],
        "minutes_of_history": available,
        "points": _downsample(points, MAX_POINTS),
        "table": _downsample(points, TABLE_ROWS),
        "range_return_pct": points[-1]["return_pct"],
        "range_benchmark_pct": points[-1]["benchmark_pct"],
        "total_return_pct": float(metrics.change_pct(STARTING_CASH, pm.total_value)),
        "benchmark_return_pct": float(metrics.change_pct(bench_at(series[0][0]), bench_now)),
        "today_return_pct": float(pm.day_change_pct),
        "max_drawdown_pct": float(metrics.max_drawdown_pct(v for _, v in series)),
        "start_value": float(series[0][1]),
        "total_value": float(pm.total_value),
        "benchmark": BENCHMARK,
        "benchmark_label": BENCHMARK_LABEL,
        "started_at": portfolio.started_at(conn, user_id),
        "first_fill_time": rows[0]["filled_at"] if rows else None,
    }


def _cards(conn: sqlite3.Connection, user_id: str) -> dict:
    """Order-card counts for this visitor and the approval and decline rates."""
    counts = {"approved": 0, "auto": 0, "declined": 0, "failed": 0, "waiting": 0}
    for row in conn.execute(
        "SELECT status, auto, COUNT(*) AS n FROM order_cards WHERE user_id = ? "
        "GROUP BY status, auto",
        (user_id,),
    ):
        if row["status"] == "approved":
            counts["auto" if row["auto"] else "approved"] += row["n"]
        elif row["status"] in ("declined", "failed"):
            counts[row["status"]] += row["n"]
        else:
            counts["waiting"] += row["n"]
    decided = counts["approved"] + counts["declined"]
    return {
        "proposed": sum(counts.values()),
        "approved_by_you": counts["approved"],
        "auto_executed": counts["auto"],
        "declined": counts["declined"],
        "not_carried_out": counts["failed"],
        "waiting": counts["waiting"],
        "approval_rate_pct": metrics.rate_pct(counts["approved"], decided),
        "decline_rate_pct": metrics.rate_pct(counts["declined"], decided),
        "rates_rule": "Approval and decline rates count the cards you decided on yourself.",
    }


def _group(trades: list[dict]) -> dict:
    """Trades, closed trades, realised P&L and win rate for a group of fills."""
    realized = [dec(t["realized_pnl"]) for t in trades if t["realized_pnl"] is not None]
    stats = metrics.trade_stats(realized)
    return {
        "trades": len(trades),
        "closed_trades": stats["closed_trades"],
        "realized_pnl": stats["realized_pnl"],
        "win_rate_pct": stats["win_rate_pct"],
    }


def analytics(
    conn: sqlite3.Connection, market: Market, user_id: str, range_key: str = "1D", now=None
) -> dict:
    """Everything on the Analytics screen."""
    now = time.time() if now is None else now
    pm = portfolio_metrics(conn, market, user_id)
    trades = trade_rows(conn, user_id)
    closed = [t for t in trades if t["realized_pnl"] is not None]
    stats = metrics.trade_stats([dec(t["realized_pnl"]) for t in closed])
    perf = performance(conn, market, user_id, range_key, now)

    realized_by: dict[str, Decimal] = {}
    for t in closed:
        realized_by[t["ticker"]] = realized_by.get(t["ticker"], Decimal("0")) + dec(
            t["realized_pnl"]
        )
    unrealized_by = {p.ticker: p.unrealized_pnl for p in pm.positions}
    by_ticker = []
    for ticker in sorted(set(realized_by) | set(unrealized_by)):
        r = cents(realized_by.get(ticker, 0))
        u = cents(unrealized_by.get(ticker, 0))
        by_ticker.append(
            {
                "ticker": ticker,
                "realized_pnl": float(r),
                "unrealized_pnl": float(u),
                "total_pnl": float(cents(r + u)),
                "held": ticker in unrealized_by,
            }
        )
    by_ticker.sort(key=lambda x: (-x["total_pnl"], x["ticker"]))

    def trade_summary(t):
        """A closed trade, briefly, for best and worst trade."""
        return (
            None
            if t is None
            else {
                "ticker": t["ticker"],
                "realized_pnl": t["realized_pnl"],
                "quantity": t["quantity"],
                "time": t["time"],
            }
        )

    best = max(closed, key=lambda t: t["realized_pnl"], default=None)
    worst = min(closed, key=lambda t: t["realized_pnl"], default=None)
    first_time = _epoch(trades[-1]["time"]) if trades else None
    ranked = pm.as_dict()
    return {
        "simulated": True,
        "label": "SIM",
        "performance": perf,
        "allocation": metrics.allocation(pm, {t: TICKERS[t].sector for t in TICKERS}),
        "pnl": {
            "realized_pnl": stats["realized_pnl"],
            "unrealized_pnl": float(pm.unrealized_pnl),
            "unrealized_pnl_pct": float(pm.unrealized_pnl_pct),
            "best_position": ranked["best"],
            "worst_position": ranked["worst"],
            "by_ticker": by_ticker,
        },
        "trades": trades,
        "stats": {
            **stats,
            "best_trade": trade_summary(best),
            "worst_trade": trade_summary(worst),
            "max_drawdown_pct": perf["max_drawdown_pct"],
            "trades": len(trades),
            "trades_per_day": metrics.trades_per_day(len(trades), first_time, now),
            "closed_rule": "A closed trade is a sell; it's a win if its realised P&L is above "
            "zero.",
        },
        "you_vs_ai": {
            "you": _group([t for t in trades if t["by"] == "you"]),
            "ai": _group([t for t in trades if t["by"] == "ai"]),
            "cards": _cards(conn, user_id),
            "rule": "Copper's trades are cards you approved and auto-executed trades, including "
            "limit and stop orders placed from its cards; yours are everything else.",
        },
    }


def summary(conn: sqlite3.Connection, market: Market, user_id: str) -> dict:
    """The analytics Copper is given (and the evaluation grades against): figures only."""
    a = analytics(conn, market, user_id, "All")
    s, perf, mine, ai = a["stats"], a["performance"], a["you_vs_ai"]["you"], a["you_vs_ai"]["ai"]
    # Three realised-P&L figures, named so none can be taken for another: the total over every
    # closed trade, and that total split by who placed the trades.
    return {
        "total_realized_pnl": a["pnl"]["realized_pnl"],
        "your_trades_realized_pnl": mine["realized_pnl"],
        "copper_trades_realized_pnl": ai["realized_pnl"],
        "unrealized_pnl": a["pnl"]["unrealized_pnl"],
        "return_pct": perf["total_return_pct"],
        "return_basis": "total value against the $10,000.00 starting cash",
        "benchmark": "VOO (simulated)",
        "benchmark_return_pct": perf["benchmark_return_pct"],
        "today_return_pct": perf["today_return_pct"],
        "max_drawdown_pct": perf["max_drawdown_pct"],
        "trades": s["trades"],
        "closed_trades": s["closed_trades"],
        "wins": s["wins"],
        "losses": s["losses"],
        "win_rate_pct": s["win_rate_pct"],
        "average_gain": s["average_gain"],
        "average_loss": s["average_loss"],
        "best_trade": s["best_trade"]
        and {"ticker": s["best_trade"]["ticker"], "realized_pnl": s["best_trade"]["realized_pnl"]},
        "worst_trade": s["worst_trade"]
        and {
            "ticker": s["worst_trade"]["ticker"],
            "realized_pnl": s["worst_trade"]["realized_pnl"],
        },
        "trades_per_day": s["trades_per_day"],
        "your_trades": mine["trades"],
        "your_closed_trades": mine["closed_trades"],
        "your_win_rate_pct": mine["win_rate_pct"],
        "copper_trades": ai["trades"],
        "copper_closed_trades": ai["closed_trades"],
        "copper_win_rate_pct": ai["win_rate_pct"],
        "cards": {k: v for k, v in a["you_vs_ai"]["cards"].items() if k != "rates_rule"},
        "concentration": a["allocation"]["concentration"]["level"],
        "concentration_rule": a["allocation"]["concentration"]["rule"],
    }


def trades_csv(rows: list[dict]) -> str:
    """Fills as CSV, with the column names in CSV_COLUMNS."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(CSV_COLUMNS)
    for t in rows:
        writer.writerow(
            [
                t["time"],
                t["ticker"],
                t["side"],
                f"{dec(t['quantity']):f}".rstrip("0").rstrip("."),
                f"{cents(t['price']):.2f}",
                f"{cents(t['total']):.2f}",
                "" if t["realized_pnl"] is None else f"{cents(t['realized_pnl']):.2f}",
                t["source_label"],
                t["order_type"],
            ]
        )
    return out.getvalue()


def filter_trades(rows: list[dict], ticker=None, side=None, source=None) -> list[dict]:
    """The trade-history filters (the screen and the CSV export use the same ones)."""
    if ticker:
        rows = [r for r in rows if r["ticker"] == ticker.upper()]
    if side:
        rows = [r for r in rows if r["side"] == side]
    if source:
        rows = [r for r in rows if r["source"] == source]
    return rows
