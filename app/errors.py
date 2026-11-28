"""JSON errors with plain messages. Unexpected errors are logged, never sent to the browser."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("copperline")

UNEXPECTED = "Something went wrong on our side. Nothing was changed. Please try again."


def _field(loc: tuple) -> str:
    """A request field's name for an error message."""
    parts = [str(p) for p in loc if p not in ("body", "query", "path")]
    return ".".join(parts) or "request"


async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """HTTP errors as {"error": message} JSON."""
    message = exc.detail if isinstance(exc.detail, str) else "The request couldn't be completed."
    return JSONResponse({"error": message}, exc.status_code, headers=exc.headers)


async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Malformed requests as a plain 422 message naming the field."""
    errors = exc.errors()
    if errors:
        first = errors[0]
        message = (
            f"Check the request: {_field(first.get('loc', ()))}: {first.get('msg', 'invalid')}."
        )
    else:
        message = "Check the request: it couldn't be read."
    return JSONResponse({"error": message}, 422)


async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    """Anything unexpected: logged, and a plain 500 with no details shown."""
    logger.exception("Unexpected error on %s %s", request.method, request.url.path)
    return JSONResponse({"error": UNEXPECTED}, 500)


def install(app: FastAPI) -> None:
    """Register the error handlers on the app."""
    app.add_exception_handler(StarletteHTTPException, http_error)
    app.add_exception_handler(RequestValidationError, validation_error)
    app.add_exception_handler(Exception, unexpected_error)
