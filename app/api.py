"""JSON API for portfolios, prices, orders and watchlists. Prices are simulated (SIM)."""

import sqlite3
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from app import portfolio
from app.db import get_db
from app.market import Market, get_market, price_events, sim_payload
from app.sessions import CurrentUser
from app.tickers import TICKERS, normalize, unknown_ticker_message
from app.trading import OrderRejected, place_market_order, portfolio_metrics

router = APIRouter(prefix="/api")

Db = Annotated[sqlite3.Connection, Depends(get_db)]
MarketDep = Annotated[Market, Depends(get_market)]


class OrderIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: str = Field(max_length=20)
    side: str = Field(max_length=10)
    shares: Decimal | None = Field(default=None, allow_inf_nan=False)
    amount: Decimal | None = Field(default=None, allow_inf_nan=False)


class WatchlistIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: str = Field(max_length=20)


class ResetIn(BaseModel):
    confirm: bool = False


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


@router.get("/stream/prices")
async def stream_prices(request: Request, market: MarketDep) -> StreamingResponse:
    return StreamingResponse(
        price_events(market, request.is_disconnected),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/orders")
def create_order(body: OrderIn, user_id: CurrentUser, conn: Db, market: MarketDep):
    try:
        fill = place_market_order(
            conn, market, user_id, body.ticker, body.side, body.shares, body.amount
        )
    except OrderRejected as exc:
        return JSONResponse({"status": "rejected", "error": exc.reason}, exc.status_code)
    return {
        "status": "filled",
        "order": fill.as_dict(),
        "portfolio": _portfolio_body(conn, market, user_id),
    }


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
