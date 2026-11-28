"""Help & support API: contact details, team, articles, cases, callbacks, system status, and the
Copperline Support chat (with its audit, "Why did Support do that?")."""

import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app import help as content
from app import limits, support
from app.ai.client import AIClient
from app.copper_api import copper_client
from app.copper_turns import CardError, address_key
from app.db import get_db, record_limit_hit
from app.limits import Limited
from app.market import Market, get_market
from app.sessions import CurrentUser, client_address, session_secret
from app.settings import Settings, get_settings

router = APIRouter(prefix="/api/support")

Db = Annotated[sqlite3.Connection, Depends(get_db)]
MarketDep = Annotated[Market, Depends(get_market)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
# The same AI client (and settings) as Copper: Cerebras only, labels, cap, timeout, logging.
ClientDep = Annotated[AIClient | None, Depends(copper_client)]


class MessageIn(BaseModel):
    """A message to Copperline Support (1 to 1,000 characters)."""

    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=support.MAX_DESCRIPTION)


class CaseIn(BaseModel):
    """A new case: a topic and a description."""

    model_config = ConfigDict(extra="forbid")
    topic: str = Field(max_length=40)
    description: str = Field(max_length=support.MAX_DESCRIPTION)


class CallbackIn(BaseModel):
    """A callback request: a name, a preferred time and a topic."""

    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=80)
    preferred_time: str = Field(max_length=80)
    topic: str = Field(max_length=40)


def _error(exc: support.SupportError | CardError) -> HTTPException:
    """A support problem as an HTTP error with its plain message."""
    return HTTPException(exc.status_code, exc.message)


def _limits(conn, settings, user_id) -> dict:
    """Messages left this hour and demo-saver mode, for the chat's notes."""
    return {
        "messages_per_hour": settings.support_messages_per_hour,
        "remaining": limits.remaining(
            conn, "support_turns", user_id, settings.support_messages_per_hour
        ),
        "close_to_limit": limits.CLOSE_TO_LIMIT,
        "saver_mode": limits.saver_mode(conn, settings),
        "saver_message": limits.SAVER_SUPPORT,
    }


@router.get("")
def get_support(user_id: CurrentUser, conn: Db, settings: SettingsDep) -> dict:
    """Everything on the Help & support screen for this visitor (contact details are fictional)."""
    return {
        "contact": content.CONTACT,
        "team": list(content.TEAM),
        "topics": list(content.TOPICS),
        "articles": list(content.ARTICLES),
        "cases": support.list_cases(conn, user_id),
        "callbacks": support.list_callbacks(conn, user_id),
        "turns": support.list_turns(conn, user_id),
        "limits": _limits(conn, settings, user_id),
    }


@router.get("/status")
def get_status(conn: Db, market: MarketDep, settings: SettingsDep) -> dict:
    """System status from live checks: price feed, Copper and Support."""
    return support.system_status(conn, market, settings)


@router.get("/cases")
def list_cases(user_id: CurrentUser, conn: Db) -> dict:
    """This visitor's cases."""
    return {"cases": support.list_cases(conn, user_id)}


@router.post("/cases", status_code=201)
def open_case(body: CaseIn, user_id: CurrentUser, conn: Db, settings: SettingsDep) -> dict:
    """Open a case from the form."""
    try:
        case = support.create_case(
            conn,
            user_id,
            body.topic,
            body.description,
            reply_seconds=settings.support_reply_seconds,
        )
    except support.SupportError as exc:
        raise _error(exc) from exc
    return {
        "case": case,
        "message": f"Case {case['reference']} opened. {case['team_member']} will reply here "
        "(a simulated reply: the support team is fictional).",
    }


@router.post("/cases/{case_id}/close")
def close_case(case_id: int, user_id: CurrentUser, conn: Db) -> dict:
    """Close one of this visitor's cases."""
    try:
        case = support.close_case(conn, user_id, case_id)
    except support.SupportError as exc:
        raise _error(exc) from exc
    return {"case": case, "message": f"Case {case['reference']} closed."}


@router.get("/callbacks")
def list_callbacks(user_id: CurrentUser, conn: Db) -> dict:
    """This visitor's callback requests."""
    return {"callbacks": support.list_callbacks(conn, user_id)}


@router.post("/callbacks", status_code=201)
def callback(body: CallbackIn, user_id: CurrentUser, conn: Db) -> dict:
    """Request a callback from the form (simulated: no real call)."""
    try:
        cb = support.request_callback(conn, user_id, body.name, body.preferred_time, body.topic)
    except support.SupportError as exc:
        raise _error(exc) from exc
    return {
        "callback": cb,
        "message": f"Callback requested ({cb['reference']}) for {cb['preferred_time']} with "
        f"{cb['team_member']}. It's simulated: no real call is made.",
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
    """One message to Copperline Support: limits, the agent, the stored turn."""
    message = body.message.strip()
    if not message:
        raise HTTPException(400, "Type a message for Copperline Support.")
    address = address_key(client_address(request, settings), session_secret(settings))
    try:
        turn = support.run_turn(conn, market, settings, user_id, address, message, client)
    except Limited as exc:
        record_limit_hit(conn, exc.kind)
        raise HTTPException(429, exc.message) from exc
    return {
        "turn": turn,
        "cases": support.list_cases(conn, user_id),
        "callbacks": support.list_callbacks(conn, user_id),
        "limits": _limits(conn, settings, user_id),
    }


@router.get("/turns/{turn_id}/details")
def details(turn_id: int, user_id: CurrentUser, conn: Db) -> dict:
    """ "Why did Support do that?" for one reply."""
    try:
        return support.turn_details(conn, user_id, turn_id)
    except CardError as exc:
        raise _error(exc) from exc
