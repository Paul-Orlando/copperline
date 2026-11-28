"""Copperline app: serves the page in static/ and the API under /api."""

import asyncio
import logging
import mimetypes
import sqlite3
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app import errors, orders, support
from app.api import router as api_router
from app.copper_api import router as copper_router
from app.db import connect
from app.market import MARKET, TICK_SECONDS, Market
from app.ops import router as ops_router
from app.security import SecurityHeadersMiddleware
from app.sessions import GuestCookieMiddleware
from app.settings import Settings, get_settings
from app.support_api import router as support_router

logger = logging.getLogger("copperline")
mimetypes.add_type("application/manifest+json", ".webmanifest")

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


def check_orders(db_path: str, market: Market) -> None:
    """Check every visitor's open orders and alerts against the latest prices."""
    conn = connect(db_path)
    try:
        orders.process(conn, market)
        support.answer_due(conn)  # simulated team replies to support cases, with a toast
    finally:
        conn.close()


async def simulate(market: Market, settings: Settings, interval: float = TICK_SECONDS) -> None:
    """The shared simulator: tick prices, fire market events now and then, check orders."""
    speed = settings.sim_speed
    every = settings.event_interval_minutes * 60 / speed if settings.event_interval_minutes else 0
    next_event = time.monotonic() + every
    while True:
        await asyncio.sleep(interval)
        try:
            market.tick(interval * speed)
            if every and time.monotonic() >= next_event:
                market.random_event()
                next_event = time.monotonic() + every
            await asyncio.to_thread(check_orders, settings.db_path, market)
        except Exception:  # one bad tick mustn't stop the market
            logger.exception("Simulator tick failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Run the price simulator while the app is up."""
    task = asyncio.create_task(simulate(MARKET, get_settings()))
    yield
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


app = FastAPI(
    title="Copperline", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
)
app.add_middleware(GuestCookieMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
errors.install(app)


def database_ok(db_path: str) -> bool:
    """Return True if the SQLite database can be opened and queried."""
    try:
        path = Path(db_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(path, timeout=5) as conn:
            conn.execute("SELECT 1").fetchone()
        return True
    except (OSError, sqlite3.Error) as exc:
        logger.error("Health check: database unavailable at %s: %s", db_path, exc)
        return False


@app.get("/api/health")
def health(settings: Annotated[Settings, Depends(get_settings)]) -> JSONResponse:
    """Health check for the host: 200 if the database answers, 503 if not."""
    if not database_ok(settings.db_path):
        return JSONResponse({"status": "unavailable"}, status_code=503)
    return JSONResponse({"status": "ok"})


app.include_router(api_router)
app.include_router(copper_router)
app.include_router(ops_router)
app.include_router(support_router)

# Mounted last so /api routes take priority.
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
