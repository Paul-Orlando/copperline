"""The owner's Operations view: totals only, never any visitor's portfolio.

Off unless OPS_PASSCODE is set (every route returns 404 without it). The passcode is entered in
a form; each address gets 5 tries an hour; a session lasts 2 hours in a signed, HTTP-only cookie.
"""

import calendar
import hashlib
import hmac
import json
import sqlite3
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app import limits
from app.ai import diagnose
from app.copper_turns import address_key
from app.db import ago, get_db, now_iso
from app.sessions import client_address, session_secret
from app.settings import Settings, get_settings

router = APIRouter()

COOKIE = "copperline_ops"
SESSION_SECONDS = 2 * 60 * 60
TRIES_PER_HOUR = 5
PAGE = Path(__file__).resolve().parent / "ops_page.html"

Db = Annotated[sqlite3.Connection, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


class LoginIn(BaseModel):
    """The owner's passcode."""

    model_config = ConfigDict(extra="forbid")
    passcode: str = Field(max_length=200)


def _enabled(settings: Settings) -> None:
    """404 unless OPS_PASSCODE is set, so the view doesn't exist without it."""
    if not settings.ops_passcode:
        raise HTTPException(404, "Not found.")


def _sign(expires: int, settings: Settings) -> str:
    """The session cookie's signature for an expiry time."""
    key = (session_secret(settings) + settings.ops_passcode).encode()
    return hmac.new(key, f"ops:{expires}".encode(), hashlib.sha256).hexdigest()


def _session_ok(request: Request, settings: Settings) -> bool:
    """True if the request carries a valid, unexpired owner session."""
    value = request.cookies.get(COOKIE, "")
    expires, _, mac = value.partition(".")
    if not expires.isdigit() or int(expires) < time.time():
        return False
    return hmac.compare_digest(mac, _sign(int(expires), settings))


@router.get("/ops", include_in_schema=False)
def ops_page(settings: SettingsDep) -> FileResponse:
    """The Operations page (404 when off)."""
    _enabled(settings)
    return FileResponse(PAGE, media_type="text/html")


@router.post("/api/ops/login")
def login(body: LoginIn, request: Request, conn: Db, settings: SettingsDep) -> JSONResponse:
    """Check the passcode (5 tries per address an hour) and start a 2-hour session."""
    _enabled(settings)
    address = address_key(client_address(request, settings), session_secret(settings))
    tries = conn.execute(
        "SELECT COUNT(*) FROM ops_attempts WHERE address = ? AND created_at >= ?",
        (address, ago(hours=1)),
    ).fetchone()[0]
    if tries >= TRIES_PER_HOUR:
        raise HTTPException(429, "Too many tries from your network. Try again within the hour.")
    if not hmac.compare_digest(body.passcode.encode(), settings.ops_passcode.encode()):
        conn.execute(
            "INSERT INTO ops_attempts (address, created_at) VALUES (?, ?)", (address, now_iso())
        )
        left = TRIES_PER_HOUR - tries - 1
        raise HTTPException(401, f"That passcode isn't right. {left} tries left this hour.")
    expires = int(time.time()) + SESSION_SECONDS
    response = JSONResponse({"ok": True, "expires_in_seconds": SESSION_SECONDS})
    response.set_cookie(
        COOKIE,
        f"{expires}.{_sign(expires, settings)}",
        max_age=SESSION_SECONDS,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
        path="/",
    )
    return response


@router.post("/api/ops/logout")
def logout(settings: SettingsDep) -> JSONResponse:
    """End the owner session."""
    _enabled(settings)
    response = JSONResponse({"ok": True})
    response.delete_cookie(COOKIE, path="/")
    return response


@router.get("/api/ops/ai-check")
def ai_check(request: Request, settings: SettingsDep) -> dict:
    """The AI key check, for a signed-in owner: facts about the loaded key (never the key),
    OpenRouter's answer for it, the exact AI request the app builds, and settings that differ."""
    _enabled(settings)
    if not _session_ok(request, settings):
        raise HTTPException(401, "Enter the passcode first.")
    return diagnose.ai_check(settings)


@router.get("/api/ops/summary")
def summary(request: Request, conn: Db, settings: SettingsDep) -> dict:
    """The totals, for a signed-in owner, plus the owner's own address as the limits see it
    (only theirs, never a visitor's), to check TRUSTED_PROXIES behind a host's proxy."""
    _enabled(settings)
    if not _session_ok(request, settings):
        raise HTTPException(401, "Enter the passcode first.")
    peer = request.client.host if request.client else "unknown"
    seen = client_address(request, settings)
    return {
        **totals(conn, settings),
        "you": {
            "address_counted": seen,
            "connected_from": peer,
            "forwarded_header_used": seen != peer,
            "trusted_proxies": settings.trusted_proxies or "(none)",
        },
    }


def _p95(values: list[float]) -> float:
    """The 95th percentile of some values (0 if there are none)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))]


def totals(conn: sqlite3.Connection, settings: Settings, now: datetime | None = None) -> dict:
    """Counts and sums across all visitors. Nothing here identifies a visitor or a portfolio."""
    now = now or datetime.now(UTC)
    day_ago = (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    def count(sql: str, *args) -> int:
        """One COUNT(*) query's result."""
        return conn.execute(sql, args).fetchone()[0]

    cards = {"proposed": 0, "approved": 0, "auto_executed": 0, "declined": 0, "failed": 0}
    for row in conn.execute("SELECT status, auto, COUNT(*) AS n FROM order_cards GROUP BY 1, 2"):
        cards["proposed"] += row["n"]
        if row["status"] == "approved":
            cards["auto_executed" if row["auto"] else "approved"] += row["n"]
        elif row["status"] in ("declined", "failed"):
            cards[row["status"]] += row["n"]

    seconds, failed_calls, retries, withheld, json_retries = [], 0, 0, 0, 0
    for row in conn.execute(
        "SELECT provider, seconds, audit FROM copper_turns WHERE status = 'done'"
    ):
        audit = json.loads(row["audit"] or "{}")
        calls = audit.get("calls", [])
        failed_calls += sum(1 for c in calls if c.get("error"))
        if row["provider"] and row["provider"] != "stub":
            seconds.append(float(row["seconds"] or 0))
        for check in audit.get("checks", []):
            if check.get("name") == "grounding" and check.get("retried"):
                retries += 1
            if check.get("name") == "reply_format" and check.get("retried"):
                json_retries += 1
        withheld += len(audit.get("withheld", []))

    # Limits reached, by kind (app/limits.py and the trade limit).
    reached = {"copper_visitor": 0, "support_visitor": 0, "ai_address": 0, "trades": 0}
    for row in conn.execute("SELECT kind, COUNT(*) AS n FROM limit_hits GROUP BY kind"):
        reached[row["kind"]] = reached.get(row["kind"], 0) + row["n"]

    # Replies the context guard stopped (app/ai/context_guard.py), Copper and Support together.
    guarded = {"context_missing": 0, "context_dropped": 0}
    for table in limits.AI_TABLES:
        for row in conn.execute(
            f"SELECT fallback, COUNT(*) AS n FROM {table} "  # noqa: S608
            "WHERE status = 'done' AND fallback IN ('context_missing', 'context_dropped') "
            "GROUP BY fallback"
        ):
            guarded[row["fallback"]] += row["n"]

    def ai_cost(prefix: str) -> float:
        """Estimated AI cost of Copper and Copperline Support together, for a day or a month
        (a created_at prefix), the same calls the daily budget counts."""
        return sum(
            conn.execute(
                f"SELECT COALESCE(SUM(cost_usd), 0) FROM {table} "  # noqa: S608
                "WHERE substr(created_at, 1, ?) = ?",
                (len(prefix), prefix),
            ).fetchone()[0]
            for table in limits.AI_TABLES
        )

    days = []
    for back in range(6, -1, -1):
        day = (now - timedelta(days=back)).strftime("%Y-%m-%d")
        days.append({"date": day, "cost_usd": round(ai_cost(day), 4)})
    month_cost = ai_cost(now.strftime("%Y-%m"))
    cap = settings.openrouter_monthly_cap
    days_in_month = calendar.monthrange(now.year, now.month)[1]

    return {
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "totals_only": True,
        "visitors": {
            "total": count("SELECT COUNT(*) FROM users"),
            "new_last_24h": count("SELECT COUNT(*) FROM users WHERE created_at >= ?", day_ago),
        },
        "copper_messages": {
            "total": count("SELECT COUNT(*) FROM copper_turns WHERE status = 'done'"),
            "last_24h": count(
                "SELECT COUNT(*) FROM copper_turns WHERE status = 'done' AND created_at >= ?",
                day_ago,
            ),
        },
        "trades": {
            "total": count("SELECT COUNT(*) FROM orders WHERE status = 'filled'"),
            "last_24h": count(
                "SELECT COUNT(*) FROM orders WHERE status = 'filled' "
                "AND COALESCE(updated_at, created_at) >= ?",
                day_ago,
            ),
        },
        "cards": cards,
        "ai_health": {
            "replies": len(seconds),
            "average_seconds": round(sum(seconds) / len(seconds), 3) if seconds else 0.0,
            "p95_seconds": round(_p95(seconds), 3),
            "failed_calls": failed_calls,
            "grounding_retries": retries,
            "json_retries": json_retries,
            "withheld_figures": withheld,
            "fallback_replies": count(
                "SELECT COUNT(*) FROM copper_turns WHERE status = 'done' AND fallback IS NOT NULL"
            ),
            # Copper and Support: data missing before a call, or context possibly dropped.
            "context_missing": guarded["context_missing"],
            "context_dropped": guarded["context_dropped"],
        },
        "limits_reached": reached,
        "today": {
            "ai_spend_usd": limits.todays_ai_spend(conn),
            "daily_budget_usd": settings.daily_ai_budget_usd,
            "saver_mode": limits.saver_mode(conn, settings),
        },
        "cost": {
            "monthly_cap_usd": cap,
            "daily_budget_usd": round(cap / days_in_month, 4),
            "month_to_date_usd": round(month_cost, 4),
            "month_to_date_pct_of_cap": round(month_cost / cap * 100, 2) if cap else None,
            "last_7_days": days,
            "estimate_note": "Estimated from the cost OpenRouter reports for each AI call.",
        },
    }
