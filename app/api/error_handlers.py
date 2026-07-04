"""Centralized exception handling.

All domain exceptions are caught in exactly one place and translated to
HTTP responses here, instead of every route handler doing its own
try/except. This keeps routes thin and guarantees a consistent error
response shape across the whole API.
"""

import logging

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from app.core.exceptions import (
    AliasConflictError,
    CodeGenerationExhaustedError,
    ShortUrlExpiredError,
    ShortUrlNotFoundError,
)

logger = logging.getLogger("app.errors")


def _error_response(status_code: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"detail": message})


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AliasConflictError)
    async def alias_conflict_handler(request: Request, exc: AliasConflictError) -> JSONResponse:
        return _error_response(status.HTTP_409_CONFLICT, str(exc))

    @app.exception_handler(ShortUrlNotFoundError)
    async def not_found_handler(request: Request, exc: ShortUrlNotFoundError) -> JSONResponse:
        return _error_response(status.HTTP_404_NOT_FOUND, str(exc))

    @app.exception_handler(ShortUrlExpiredError)
    async def expired_handler(request: Request, exc: ShortUrlExpiredError) -> JSONResponse:
        return _error_response(status.HTTP_410_GONE, str(exc))

    @app.exception_handler(CodeGenerationExhaustedError)
    async def generation_exhausted_handler(
        request: Request, exc: CodeGenerationExhaustedError
    ) -> JSONResponse:
        logger.error("code_generation_exhausted", extra={"attempts": exc.attempts})
        return _error_response(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc))

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        # Last line of defense: never leak a stack trace or internal detail
        # to the client, but log it in full so it's debuggable from logs.
        logger.exception("unhandled_exception", extra={"path": request.url.path})
        return _error_response(
            status.HTTP_500_INTERNAL_SERVER_ERROR, "An unexpected error occurred"
        )
