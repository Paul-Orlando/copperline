"""Help & support API: contact details, team, articles, cases, callbacks, system status, and the
Copperline Support chat (with its audit, "Why did Support do that?")."""

import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app import help as content
from app import support
from app.ai.client import AIClient
from app.copper_api import copper_client
from app.copper_turns import CardError, Limited, address_key
from app.db import get_db, record_limit_hit
from app.market import Market, get_market
from app.sessions import CurrentUser, session_secret
from app.settings import Settings, get_settings

router = APIRouter(prefix="/api/support")

Db = Annotated[sqlite3.Connection, Depends(get_db)]
MarketDep = Annotated[Market, Depends(get_market)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
# The same AI client (and settings) as Copper: Cerebras only, labels, cap, timeout, logging.
ClientDep = Annotated[AIClient | None, Depends(copper_client)]


class MessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=support.MAX_DESCRIPTION)


class CaseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: str = Field(max_length=40)
    description: str = Field(max_length=support.MAX_DESCRIPTION)


class CallbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=80)
    preferred_time: str = Field(max_length=80)
    topic: str = Field(max_length=40)


def _error(exc: support.SupportError | CardError) -> HTTPException:
    return HTTPException(exc.status_code, exc.message)


@router.get("")
def get_support(user_id: CurrentUser, conn: Db) -> dict:
    """Everything on the Help & support screen for this visitor (contact details are fictional)."""
    return {
        "contact": content.CONTACT,
        "team": list(content.TEAM),
        "topics": list(content.TOPICS),
        "articles": list(content.ARTICLES),
        "cases": support.list_cases(conn, user_id),
        "callbacks": support.list_callbacks(conn, user_id),
        "turns": support.list_turns(conn, user_id),
        "limits": {"messages_per_hour": support.SUPPORT_MESSAGES_PER_HOUR},
    }


@router.get("/status")
def get_status(conn: Db, market: MarketDep, settings: SettingsDep) -> dict:
    return support.system_status(conn, market, settings)


@router.get("/cases")
def list_cases(user_id: CurrentUser, conn: Db) -> dict:
    return {"cases": support.list_cases(conn, user_id)}


@router.post("/cases", status_code=201)
def open_case(body: CaseIn, user_id: CurrentUser, conn: Db, settings: SettingsDep) -> dict:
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
    try:
        case = support.close_case(conn, user_id, case_id)
    except support.SupportError as exc:
        raise _error(exc) from exc
    return {"case": case, "message": f"Case {case['reference']} closed."}


@router.get("/callbacks")
def list_callbacks(user_id: CurrentUser, conn: Db) -> dict:
    return {"callbacks": support.list_callbacks(conn, user_id)}


@router.post("/callbacks", status_code=201)
def callback(body: CallbackIn, user_id: CurrentUser, conn: Db) -> dict:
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
    message = body.message.strip()
    if not message:
        raise HTTPException(400, "Type a message for Copperline Support.")
    host = request.client.host if request.client else "unknown"
    address = address_key(host, session_secret(settings))
    try:
        turn = support.run_turn(conn, market, settings, user_id, address, message, client)
    except Limited as exc:
        record_limit_hit(conn, exc.kind)
        raise HTTPException(429, exc.message) from exc
    return {
        "turn": turn,
        "cases": support.list_cases(conn, user_id),
        "callbacks": support.list_callbacks(conn, user_id),
    }


@router.get("/turns/{turn_id}/details")
def details(turn_id: int, user_id: CurrentUser, conn: Db) -> dict:
    try:
        return support.turn_details(conn, user_id, turn_id)
    except CardError as exc:
        raise _error(exc) from exc
