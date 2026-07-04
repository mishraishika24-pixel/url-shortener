"""Dependency-injection factories.

Chains FastAPI's Depends() system: a request-scoped DB session builds a
repository, which builds the service. Routes only ever ask for a
UrlService — they never see the session or repository directly.
"""

from fastapi import Depends
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.repositories.url_repository import UrlRepository
from app.services.url_service import UrlService


def get_url_repository(db: Session = Depends(get_db)) -> UrlRepository:
    return UrlRepository(db)


def get_url_service(repo: UrlRepository = Depends(get_url_repository)) -> UrlService:
    return UrlService(repo)
