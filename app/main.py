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
from app.core.config import get_settings
from app.core.logging import configure_logging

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

    app.include_router(health_router)

    logger.info("app_startup", extra={"environment": settings.environment})
    return app


app = create_app()
