"""Copper's API: messages, order cards (approve, decline), auto-execute and the audit."""

import sqlite3
import threading
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app import copper_turns, limits
from app.ai.client import AIClient, get_ai_client
from app.copper_turns import CardError, Limited
from app.db import get_db, record_limit_hit
from app.market import Market, get_market
from app.sessions import CurrentUser, client_address, session_secret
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
    """A message to Copper (1 to 1,000 characters)."""

    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=copper_turns.MAX_MESSAGE_CHARS)


class AutoExecuteIn(BaseModel):
    """Turn auto-execute on or off."""

    model_config = ConfigDict(extra="forbid")
    on: bool


def _portfolio(conn, market, user_id) -> dict:
    """The portfolio's figures with the SIM label."""
    return {"simulated": True, "label": "SIM", **portfolio_metrics(conn, market, user_id).as_dict()}


def _card_error(exc: CardError) -> HTTPException:
    """A card problem as an HTTP error with its plain message."""
    return HTTPException(exc.status_code, exc.message)


def _limits(conn, settings, user_id) -> dict:
    """Messages left this hour and demo-saver mode, for the panel's notes."""
    return {
        "messages_per_hour": settings.copper_messages_per_hour,
        "remaining": limits.remaining(
            conn, "copper_turns", user_id, settings.copper_messages_per_hour
        ),
        "close_to_limit": limits.CLOSE_TO_LIMIT,
        "saver_mode": limits.saver_mode(conn, settings),
        "saver_message": limits.SAVER_COPPER,
    }


@router.get("")
def get_copper(user_id: CurrentUser, conn: Db, settings: SettingsDep) -> dict:
    """The Copper panel: auto-execute, the conversation and what's left this hour."""
    return {
        "auto_execute": copper_turns.auto_execute_on(conn, user_id),
        "turns": copper_turns.list_turns(conn, user_id),
        "limits": _limits(conn, settings, user_id),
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
    """One message to Copper: limits, the agent, the stored turn and its cards."""
    message = body.message.strip()
    if not message:
        raise HTTPException(400, "Type a message for Copper.")
    address = copper_turns.address_key(client_address(request, settings), session_secret(settings))
    try:
        turn = copper_turns.run_turn(conn, market, settings, user_id, address, message, client)
    except Limited as exc:
        record_limit_hit(conn, exc.kind)
        raise HTTPException(429, exc.message) from exc
    return {
        "turn": turn,
        "portfolio": _portfolio(conn, market, user_id),
        "limits": _limits(conn, settings, user_id),
    }


@router.post("/auto-execute")
def set_auto_execute(body: AutoExecuteIn, user_id: CurrentUser, conn: Db) -> dict:
    """Turn auto-execute on or off for this visitor."""
    copper_turns.set_auto_execute(conn, user_id, body.on)
    return {"auto_execute": body.on}


@router.post("/cards/{card_id}/approve")
def approve(
    card_id: int, user_id: CurrentUser, conn: Db, market: MarketDep, settings: SettingsDep
) -> dict:
    """Carry out a card (Risk runs again for trades)."""
    try:
        result = copper_turns.approve_card(
            conn, market, user_id, card_id, trades_per_hour=settings.trades_per_hour
        )
    except CardError as exc:
        raise _card_error(exc) from exc
    return {**result, "portfolio": _portfolio(conn, market, user_id)}


@router.post("/cards/{card_id}/decline")
def decline(card_id: int, user_id: CurrentUser, conn: Db) -> dict:
    """Decline a card: nothing changes."""
    try:
        return copper_turns.decline_card(conn, user_id, card_id)
    except CardError as exc:
        raise _card_error(exc) from exc


@router.get("/turns/{turn_id}/details")
def details(turn_id: int, user_id: CurrentUser, conn: Db) -> dict:
    """ "Why did Copper do that?" for one reply."""
    try:
        return copper_turns.turn_details(conn, user_id, turn_id)
    except CardError as exc:
        raise _card_error(exc) from exc
