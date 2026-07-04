"""Application entrypoint: builds and configures the FastAPI app.

Uses an explicit factory function (rather than a module-level `app`
built by side effects) so tests can construct fresh app instances with
overridden dependencies without import-order surprises.
"""

import logging

from fastapi import FastAPI

from app.api.error_handlers import register_exception_handlers
from app.api.middleware import RequestLoggingMiddleware
from app.api.routes.health import router as health_router
from app.api.routes.redirect import router as redirect_router
from app.api.routes.urls import router as urls_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.services.cache import ShortUrlCache

logger = logging.getLogger("app.main")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title=settings.app_name,
        description="Production-ready URL Shortener REST API service.",
        version="0.1.0",
    )

    app.add_middleware(RequestLoggingMiddleware)
    register_exception_handlers(app)

    # One cache instance for the lifetime of the app, shared across all
    # requests via app.state (see app.api.deps.get_short_url_cache).
    app.state.short_url_cache = ShortUrlCache(
        maxsize=settings.cache_max_size, ttl_seconds=settings.cache_ttl_seconds
    )

    app.include_router(health_router)
    app.include_router(urls_router)
    # Catch-all redirect route must be registered last: it matches
    # `/{code}` and would otherwise shadow /health, /ready, /docs, etc.
    app.include_router(redirect_router)

    logger.info("app_startup", extra={"environment": settings.environment})
    return app


app = create_app()
