"""Guest sessions: a signed, HTTP-only cookie identifies each visitor's private portfolio.

A visitor without a valid cookie gets a new guest user ($10,000 cash, default watchlist). The
cookie is set by `GuestCookieMiddleware`, so it is also sent on error responses.
"""

import hashlib
import hmac
import logging
import secrets
import sqlite3
from typing import Annotated

from fastapi import Depends, Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from app import portfolio
from app.db import get_db
from app.settings import Settings, get_settings

logger = logging.getLogger("copperline")

COOKIE_NAME = "copperline_guest"
COOKIE_MAX_AGE = 60 * 60 * 24 * 30
_STATE_KEY = "guest_cookie"
_process_secret: str | None = None


def session_secret(settings: Settings) -> str:
    """The configured secret, or one made for this process (guests reset on restart)."""
    global _process_secret
    if settings.session_secret:
        return settings.session_secret
    if _process_secret is None:
        _process_secret = secrets.token_urlsafe(32)
        logger.warning("SESSION_SECRET is not set; guest sessions last until the app restarts.")
    return _process_secret


def sign(user_id: str, secret: str) -> str:
    mac = hmac.new(secret.encode(), user_id.encode(), hashlib.sha256).hexdigest()
    return f"{user_id}.{mac}"


def verify(value: str, secret: str) -> str | None:
    user_id, _, mac = value.rpartition(".")
    if not user_id or not mac:
        return None
    expected = sign(user_id, secret).rpartition(".")[2]
    return user_id if hmac.compare_digest(mac, expected) else None


def current_user(
    request: Request,
    conn: Annotated[sqlite3.Connection, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> str:
    secret = session_secret(settings)
    raw = request.cookies.get(COOKIE_NAME)
    user_id = verify(raw, secret) if raw else None
    if user_id and portfolio.user_exists(conn, user_id):
        return user_id

    user_id = portfolio.create_user(conn)
    request.state.guest_cookie = {
        "key": COOKIE_NAME,
        "value": sign(user_id, secret),
        "max_age": COOKIE_MAX_AGE,
        "httponly": True,
        "samesite": "lax",
        "secure": settings.app_url.startswith("https://"),
        "path": "/",
    }
    return user_id


CurrentUser = Annotated[str, Depends(current_user)]


class GuestCookieMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        cookie = getattr(request.state, _STATE_KEY, None)
        if cookie:
            response.set_cookie(**cookie)
        return response
