"""Dependency-injection factories.

Chains FastAPI's Depends() system: a request-scoped DB session builds a
repository, which builds the service. Routes only ever ask for a
UrlService — they never see the session or repository directly.
"""

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.repositories.url_repository import UrlRepository
from app.services.cache import ShortUrlCache
from app.services.url_service import UrlService


def get_url_repository(db: Session = Depends(get_db)) -> UrlRepository:
    return UrlRepository(db)


def get_short_url_cache(request: Request) -> ShortUrlCache:
    """Returns the single cache instance created once at app startup
    (see app.main.create_app), rather than building a new cache per
    request — an in-process cache is only useful if requests share it.
    """
    return request.app.state.short_url_cache


def get_url_service(
    repo: UrlRepository = Depends(get_url_repository),
    cache: ShortUrlCache = Depends(get_short_url_cache),
) -> UrlService:
    return UrlService(repo, cache=cache)
