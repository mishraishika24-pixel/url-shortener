"""Unit tests for UrlService business logic.

These exercise the service against a real (in-memory SQLite) database via
UrlRepository rather than mocking the repository, because the behavior
under test (unique-constraint collisions, atomic increments) only manifests
against a real DB engine enforcing the constraint.
"""

from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import Settings
from app.core.exceptions import (
    AliasConflictError,
    CodeGenerationExhaustedError,
    ShortUrlExpiredError,
    ShortUrlNotFoundError,
)
from app.repositories.url_repository import UrlRepository
from app.services.url_service import UrlService


@pytest.fixture
def service(db_session):
    settings = Settings(database_url="sqlite:///:memory:")
    return UrlService(UrlRepository(db_session), settings=settings)


def test_create_short_url_generates_unique_code(service):
    short_url = service.create_short_url(original_url="https://example.com/a")

    assert short_url.id is not None
    assert len(short_url.code) == 7
    assert short_url.is_custom_alias is False
    assert short_url.access_count == 0


def test_create_short_url_with_custom_alias(service):
    short_url = service.create_short_url(
        original_url="https://example.com/b", custom_alias="my-alias"
    )

    assert short_url.code == "my-alias"
    assert short_url.is_custom_alias is True


def test_create_short_url_with_duplicate_alias_raises_conflict(service):
    service.create_short_url(original_url="https://example.com/c", custom_alias="taken")

    with pytest.raises(AliasConflictError):
        service.create_short_url(original_url="https://example.com/d", custom_alias="taken")


def test_create_short_url_exhausts_generation_attempts(db_session, monkeypatch):
    settings = Settings(database_url="sqlite:///:memory:", max_generation_attempts=2)
    service = UrlService(UrlRepository(db_session), settings=settings)

    # Force every "random" code to collide with itself: create the alias
    # up front, then patch the generator to only ever produce that code.
    service.create_short_url(original_url="https://example.com/e", custom_alias="dupe")
    monkeypatch.setattr("app.services.url_service.generate_code", lambda length: "dupe")

    with pytest.raises(CodeGenerationExhaustedError) as exc_info:
        service.create_short_url(original_url="https://example.com/f")

    assert exc_info.value.attempts == 2


def test_resolve_returns_url_and_increments_access_count(service):
    created = service.create_short_url(original_url="https://example.com/g")

    resolved_first = service.resolve(created.code)
    resolved_second = service.resolve(created.code)

    assert resolved_first.original_url == "https://example.com/g"
    assert resolved_second.access_count == 2


def test_resolve_unknown_code_raises_not_found(service):
    with pytest.raises(ShortUrlNotFoundError):
        service.resolve("does-not-exist")


def test_resolve_expired_code_raises_expired(service):
    past = datetime.now(UTC) - timedelta(minutes=1)
    created = service.create_short_url(original_url="https://example.com/h", expires_at=past)

    with pytest.raises(ShortUrlExpiredError):
        service.resolve(created.code)


def test_get_metadata_is_available_even_after_expiry(service):
    past = datetime.now(UTC) - timedelta(minutes=1)
    created = service.create_short_url(original_url="https://example.com/i", expires_at=past)

    metadata = service.get_metadata(created.code)

    assert metadata.original_url == "https://example.com/i"


def test_get_metadata_unknown_code_raises_not_found(service):
    with pytest.raises(ShortUrlNotFoundError):
        service.get_metadata("does-not-exist")
