"""Creation and metadata endpoints.

Kept deliberately thin: routes only translate HTTP <-> schemas and call
the service. All business rules (collision handling, expiration) live in
UrlService so they're testable without spinning up HTTP at all.
"""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, status

from app.api.deps import get_url_service
from app.core.config import Settings, get_settings
from app.models.short_url import ShortUrl
from app.schemas.short_url import CreateShortUrlRequest, ShortUrlMetadataResponse, ShortUrlResponse
from app.services.url_service import UrlService

router = APIRouter(prefix="/api/v1/urls", tags=["urls"])


def _build_short_link(base_url: str, code: str) -> str:
    return f"{base_url.rstrip('/')}/{code}"


def _to_response(short_url: ShortUrl, base_url: str) -> ShortUrlResponse:
    return ShortUrlResponse(
        code=short_url.code,
        short_url=_build_short_link(base_url, short_url.code),
        original_url=short_url.original_url,
        is_custom_alias=short_url.is_custom_alias,
        created_at=short_url.created_at,
        expires_at=short_url.expires_at,
    )


def _to_metadata_response(short_url: ShortUrl, base_url: str) -> ShortUrlMetadataResponse:
    return ShortUrlMetadataResponse(
        code=short_url.code,
        short_url=_build_short_link(base_url, short_url.code),
        original_url=short_url.original_url,
        is_custom_alias=short_url.is_custom_alias,
        access_count=short_url.access_count,
        created_at=short_url.created_at,
        expires_at=short_url.expires_at,
    )


@router.post("", response_model=ShortUrlResponse, status_code=status.HTTP_201_CREATED)
def create_short_url(
    payload: CreateShortUrlRequest,
    service: UrlService = Depends(get_url_service),
    settings: Settings = Depends(get_settings),
) -> ShortUrlResponse:
    expires_at = None
    if payload.expires_in_minutes is not None:
        expires_at = datetime.now(UTC) + timedelta(minutes=payload.expires_in_minutes)

    short_url = service.create_short_url(
        original_url=str(payload.url),
        custom_alias=payload.custom_alias,
        expires_at=expires_at,
    )
    return _to_response(short_url, settings.base_url)


@router.get("/{code}", response_model=ShortUrlMetadataResponse)
def get_short_url_metadata(
    code: str,
    service: UrlService = Depends(get_url_service),
    settings: Settings = Depends(get_settings),
) -> ShortUrlMetadataResponse:
    short_url = service.get_metadata(code)
    return _to_metadata_response(short_url, settings.base_url)
