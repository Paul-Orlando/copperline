"""Copperline app: serves the page in static/ and the API under /api."""

import logging
import sqlite3
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.security import SecurityHeadersMiddleware
from app.settings import Settings, get_settings

logger = logging.getLogger("copperline")

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

app = FastAPI(title="Copperline", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(SecurityHeadersMiddleware)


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


# Mounted last so /api routes take priority.
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
