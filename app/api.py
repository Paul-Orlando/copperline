"""JSON API for portfolios, prices, orders, alerts, market events and watchlists.

Prices, market events and headlines are simulated (SIM).
"""

import sqlite3
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from app import analytics, orders, portfolio
from app.agents.cards import CardRefused, trade_card
from app.db import connect, get_db, record_limit_hit
from app.market import Market, get_market, price_events, sim_payload
from app.money import cents, fmt_money
from app.sessions import CurrentUser
from app.settings import Settings, get_settings
from app.tickers import TICKERS, normalize, unknown_ticker_message
from app.trading import OrderRejected, portfolio_metrics, recent_fills

router = APIRouter(prefix="/api")

Db = Annotated[sqlite3.Connection, Depends(get_db)]
MarketDep = Annotated[Market, Depends(get_market)]


class OrderIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: str = Field(max_length=20)
    side: str = Field(max_length=10)
    shares: Decimal | None = Field(default=None, allow_inf_nan=False)
    amount: Decimal | None = Field(default=None, allow_inf_nan=False)
    order_type: str = Field(default="market", max_length=12)
    limit_price: Decimal | None = Field(default=None, allow_inf_nan=False)
    stop_price: Decimal | None = Field(default=None, allow_inf_nan=False)


class AlertIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: str = Field(max_length=20)
    condition: str = Field(max_length=10)
    price: Decimal = Field(allow_inf_nan=False)


class WatchlistIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: str = Field(max_length=20)


class ResetIn(BaseModel):
    confirm: bool = False


def _downsample(points: list[tuple[int, float]], count: int | None) -> list[tuple[int, float]]:
    """Keep about `count` evenly spaced points, always including the latest."""
    if not count or len(points) <= count:
        return points
    step = len(points) / count
    picked = [points[int(i * step)] for i in range(count - 1)]
    return [*picked, points[-1]]


def _portfolio_body(conn, market, user_id) -> dict:
    return {"simulated": True, "label": "SIM", **portfolio_metrics(conn, market, user_id).as_dict()}


def _watchlist_body(conn, market, user_id, message: str | None = None) -> dict:
    body = {
        "simulated": True,
        "label": "SIM",
        "watchlist": [market.quote(t) for t in portfolio.watchlist(conn, user_id)],
    }
    if message:
        body["message"] = message
    return body


def _known_ticker(raw: str) -> str:
    ticker = normalize(raw)
    if ticker not in TICKERS:
        raise HTTPException(400, unknown_ticker_message(raw))
    return ticker


@router.get("/portfolio")
def get_portfolio(user_id: CurrentUser, conn: Db, market: MarketDep) -> dict:
    return _portfolio_body(conn, market, user_id)


@router.post("/portfolio/reset")
def reset_portfolio(body: ResetIn, user_id: CurrentUser, conn: Db, market: MarketDep) -> dict:
    if not body.confirm:
        raise HTTPException(400, "Resetting clears your portfolio. Send confirm: true to go ahead.")
    portfolio.reset(conn, user_id)
    return {
        "message": "Your portfolio was reset to $10,000 cash.",
        **_portfolio_body(conn, market, user_id),
    }


@router.get("/prices")
def get_prices(market: MarketDep) -> dict:
    return sim_payload(market.snapshot())


@router.get("/history")
def get_history(
    market: MarketDep,
    tickers: Annotated[str, Query(max_length=400)],
    points: Annotated[int | None, Query(ge=2, le=1440)] = None,
) -> dict:
    """1-day, 1-minute simulated history per ticker, optionally thinned to `points`."""
    symbols = [_known_ticker(t) for t in tickers.split(",") if t.strip()]
    if not symbols:
        raise HTTPException(400, "Name at least one ticker.")
    return {
        "simulated": True,
        "label": "SIM",
        "history": {
            s: [{"time": t, "value": v} for t, v in _downsample(market.history(s), points)]
            for s in dict.fromkeys(symbols)
        },
    }


@router.get("/stream/prices")
async def stream_prices(
    request: Request,
    market: MarketDep,
    user_id: CurrentUser,
    settings: Annotated[Settings, Depends(get_settings)],
) -> StreamingResponse:
    """Prices for everyone, plus this visitor's notifications (alerts triggered, orders filled
    or failed), each sent once."""

    async def events():
        conn = connect(settings.db_path)
        try:

            def notices():
                found = orders.take_notifications(conn, user_id)
                return [("notices", {"notices": found})] if found else []

            async for event in price_events(market, request.is_disconnected, extra=notices):
                yield event
        finally:
            conn.close()

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/events")
def get_events(
    market: MarketDep, ticker: Annotated[str | None, Query(max_length=20)] = None
) -> dict:
    """Today's simulated market events (fictional headlines), newest first."""
    tickers = None if ticker is None else [_known_ticker(ticker)]
    return {
        "simulated": True,
        "label": "Simulated headline",
        "last_event_id": market.last_event_id,
        "events": market.events(tickers),
    }


@router.get("/orders")
def list_orders(user_id: CurrentUser, conn: Db) -> dict:
    """This visitor's fills, newest first."""
    return {"orders": recent_fills(conn, user_id)}


@router.get("/orders/open")
def list_open_orders(user_id: CurrentUser, conn: Db) -> dict:
    return {"simulated": True, "orders": orders.open_orders(conn, user_id)}


@router.get("/orders/history")
def list_order_history(user_id: CurrentUser, conn: Db) -> dict:
    """Every order that isn't open: filled, cancelled, failed and rejected, newest first."""
    return {"simulated": True, "orders": orders.order_history(conn, user_id)}


@router.post("/orders/preview")
def preview_order(body: OrderIn, user_id: CurrentUser, conn: Db, market: MarketDep) -> dict:
    """What an order would cost and whether Risk would accept it. Nothing is traded or recorded."""
    try:
        card = trade_card(
            conn,
            market,
            user_id,
            body.ticker,
            body.side,
            body.shares,
            body.amount,
            order_type=body.order_type,
            limit_price=body.limit_price,
            stop_price=body.stop_price,
        )
    except CardRefused as exc:
        return {"ok": False, "reason": exc.reason}
    return {
        "ok": bool(card.risk_ok),
        "reason": card.risk_reason,
        "ticker": card.ticker,
        "side": card.side,
        "order_type": card.order_type,
        "quantity": card.quantity,
        "price": card.estimated_price,
        "estimated_total": card.estimated_total,
        "simulated": True,
    }


@router.post("/orders")
def create_order(body: OrderIn, user_id: CurrentUser, conn: Db, market: MarketDep):
    try:
        placed = orders.place_order(
            conn,
            market,
            user_id,
            body.ticker,
            body.side,
            body.order_type,
            body.shares,
            body.amount,
            body.limit_price,
            body.stop_price,
        )
    except OrderRejected as exc:
        if exc.status_code == 429:
            record_limit_hit(conn, "trades")
        return JSONResponse({"status": "rejected", "error": exc.reason}, exc.status_code)
    if placed["status"] == "filled":
        return {
            "status": "filled",
            "order": placed["fill"].as_dict(),
            "portfolio": _portfolio_body(conn, market, user_id),
        }
    order = placed["order"]
    return {
        "status": "open",
        "order": order,
        "message": f"{order['type_name'].capitalize()} order placed: {order['description']}. "
        "It waits in Orders & alerts until the price gets there.",
        "portfolio": _portfolio_body(conn, market, user_id),
    }


@router.delete("/orders/{order_id}")
def cancel_order(order_id: int, user_id: CurrentUser, conn: Db) -> dict:
    try:
        order = orders.cancel_order(conn, user_id, order_id)
    except orders.NotFound as exc:
        raise HTTPException(exc.status_code, exc.message) from exc
    return {"order": order, "message": f"Cancelled: {order['description']}."}


@router.get("/alerts")
def list_alerts(user_id: CurrentUser, conn: Db) -> dict:
    return {"simulated": True, "alerts": orders.list_alerts(conn, user_id)}


@router.post("/alerts", status_code=201)
def create_alert(body: AlertIn, user_id: CurrentUser, conn: Db, market: MarketDep):
    try:
        alert = orders.create_alert(conn, market, user_id, body.ticker, body.condition, body.price)
    except OrderRejected as exc:
        return JSONResponse({"error": exc.reason}, 400)
    return {
        "alert": alert,
        "message": f"Alert set: {alert['ticker']} {alert['condition']} "
        f"{fmt_money(cents(alert['price']))}. It triggers once.",
    }


@router.delete("/alerts/{alert_id}")
def delete_alert(alert_id: int, user_id: CurrentUser, conn: Db) -> dict:
    try:
        orders.delete_alert(conn, user_id, alert_id)
    except orders.NotFound as exc:
        raise HTTPException(exc.status_code, exc.message) from exc
    return {"message": "Alert deleted."}


@router.get("/analytics")
def get_analytics(
    user_id: CurrentUser,
    conn: Db,
    market: MarketDep,
    range_key: Annotated[str, Query(alias="range", pattern="^(1H|6H|1D|All)$")] = "1D",
) -> dict:
    """My performance: every figure from the metrics module (simulated prices)."""
    return analytics.analytics(conn, market, user_id, range_key)


@router.get("/analytics/trades.csv")
def export_trades(
    user_id: CurrentUser,
    conn: Db,
    ticker: Annotated[str | None, Query(max_length=12)] = None,
    side: Annotated[str | None, Query(pattern="^(buy|sell)$")] = None,
    source: Annotated[str | None, Query(pattern="^(you|copper|auto|order)$")] = None,
) -> Response:
    rows = analytics.filter_trades(analytics.trade_rows(conn, user_id), ticker, side, source)
    return Response(
        analytics.trades_csv(rows),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="copperline-trades.csv"'},
    )


@router.get("/me")
def get_me(user_id: CurrentUser, conn: Db) -> dict:
    return {"acknowledged": portfolio.acknowledged(conn, user_id)}


@router.post("/me/acknowledge")
def acknowledge(user_id: CurrentUser, conn: Db) -> dict:
    """The visitor read the first-visit demo notice; it isn't shown again."""
    portfolio.acknowledge(conn, user_id)
    return {"acknowledged": True}


@router.get("/watchlist")
def get_watchlist(user_id: CurrentUser, conn: Db, market: MarketDep) -> dict:
    return _watchlist_body(conn, market, user_id)


@router.post("/watchlist")
def add_watchlist(body: WatchlistIn, user_id: CurrentUser, conn: Db, market: MarketDep):
    ticker = _known_ticker(body.ticker)
    if portfolio.add_to_watchlist(conn, user_id, ticker):
        return JSONResponse(
            _watchlist_body(conn, market, user_id, f"{ticker} was added to your watchlist."), 201
        )
    return _watchlist_body(conn, market, user_id, f"{ticker} is already on your watchlist.")


@router.delete("/watchlist/{ticker}")
def remove_watchlist(ticker: str, user_id: CurrentUser, conn: Db, market: MarketDep) -> dict:
    symbol = _known_ticker(ticker)
    if not portfolio.remove_from_watchlist(conn, user_id, symbol):
        raise HTTPException(404, f"{symbol} isn't on your watchlist.")
    return _watchlist_body(conn, market, user_id, f"{symbol} was removed from your watchlist.")
