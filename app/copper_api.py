"""Copper's API: messages, order cards (approve, decline), auto-execute and the audit."""

import sqlite3
import threading
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app import copper_turns
from app.ai.client import AIClient, get_ai_client
from app.copper_turns import CardError, Limited
from app.db import get_db, record_limit_hit
from app.market import Market, get_market
from app.sessions import CurrentUser, session_secret
from app.settings import Settings, get_settings
from app.trading import portfolio_metrics

router = APIRouter(prefix="/api/copper")

Db = Annotated[sqlite3.Connection, Depends(get_db)]
MarketDep = Annotated[Market, Depends(get_market)]
SettingsDep = Annotated[Settings, Depends(get_settings)]

_clients: dict[tuple, AIClient | None] = {}
_clients_lock = threading.Lock()


def copper_client(settings: SettingsDep) -> AIClient | None:
    """One AI client per configuration; None without an API key (the fallback answers)."""
    key = (
        settings.openrouter_api_key,
        settings.openrouter_base_url,
        settings.openrouter_model,
        settings.openrouter_provider,
        settings.app_url,
    )
    with _clients_lock:
        if key not in _clients:
            _clients[key] = get_ai_client(settings)
        return _clients[key]


ClientDep = Annotated[AIClient | None, Depends(copper_client)]


class MessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=copper_turns.MAX_MESSAGE_CHARS)


class AutoExecuteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: bool


def _portfolio(conn, market, user_id) -> dict:
    return {"simulated": True, "label": "SIM", **portfolio_metrics(conn, market, user_id).as_dict()}


def _card_error(exc: CardError) -> HTTPException:
    return HTTPException(exc.status_code, exc.message)


@router.get("")
def get_copper(user_id: CurrentUser, conn: Db) -> dict:
    return {
        "auto_execute": copper_turns.auto_execute_on(conn, user_id),
        "turns": copper_turns.list_turns(conn, user_id),
        "limits": {"messages_per_hour": copper_turns.MESSAGES_PER_HOUR},
    }


@router.post("/messages")
def post_message(
    body: MessageIn,
    request: Request,
    user_id: CurrentUser,
    conn: Db,
    market: MarketDep,
    settings: SettingsDep,
    client: ClientDep,
) -> dict:
    message = body.message.strip()
    if not message:
        raise HTTPException(400, "Type a message for Copper.")
    host = request.client.host if request.client else "unknown"
    address = copper_turns.address_key(host, session_secret(settings))
    try:
        turn = copper_turns.run_turn(conn, market, user_id, address, message, client)
    except Limited as exc:
        record_limit_hit(conn, exc.kind)
        raise HTTPException(429, exc.message) from exc
    return {"turn": turn, "portfolio": _portfolio(conn, market, user_id)}


@router.post("/auto-execute")
def set_auto_execute(body: AutoExecuteIn, user_id: CurrentUser, conn: Db) -> dict:
    copper_turns.set_auto_execute(conn, user_id, body.on)
    return {"auto_execute": body.on}


@router.post("/cards/{card_id}/approve")
def approve(card_id: int, user_id: CurrentUser, conn: Db, market: MarketDep) -> dict:
    try:
        result = copper_turns.approve_card(conn, market, user_id, card_id)
    except CardError as exc:
        raise _card_error(exc) from exc
    return {**result, "portfolio": _portfolio(conn, market, user_id)}


@router.post("/cards/{card_id}/decline")
def decline(card_id: int, user_id: CurrentUser, conn: Db) -> dict:
    try:
        return copper_turns.decline_card(conn, user_id, card_id)
    except CardError as exc:
        raise _card_error(exc) from exc


@router.get("/turns/{turn_id}/details")
def details(turn_id: int, user_id: CurrentUser, conn: Db) -> dict:
    try:
        return copper_turns.turn_details(conn, user_id, turn_id)
    except CardError as exc:
        raise _card_error(exc) from exc
