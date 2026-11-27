"""Copperline app: serves the page in static/ and the API under /api."""

import asyncio
import logging
import sqlite3
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app import errors
from app.api import router as api_router
from app.copper_api import router as copper_router
from app.market import MARKET
from app.security import SecurityHeadersMiddleware
from app.sessions import GuestCookieMiddleware
from app.settings import Settings, get_settings

logger = logging.getLogger("copperline")

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Run the price simulator while the app is up."""
    task = asyncio.create_task(MARKET.run())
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
    if not database_ok(settings.db_path):
        return JSONResponse({"status": "unavailable"}, status_code=503)
    return JSONResponse({"status": "ok"})


app.include_router(api_router)
app.include_router(copper_router)

# Mounted last so /api routes take priority.
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
