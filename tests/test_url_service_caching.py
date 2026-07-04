"""Tests that UrlService actually uses the cache on the redirect path:
a repeated resolve() for the same code must not re-read the database, but
must still record the hit (access_count increments on every call, cached
or not) — the two properties the M5 milestone specifically targets.
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest

from app.core.config import Settings
from app.core.exceptions import ShortUrlExpiredError
from app.repositories.url_repository import UrlRepository
from app.services.cache import ShortUrlCache
from app.services.url_service import UrlService


@pytest.fixture
def settings():
    return Settings(database_url="sqlite:///:memory:", cache_max_size=100, cache_ttl_seconds=60)


@pytest.fixture
def spy_repo(db_session):
    """A real repository wrapped in a MagicMock spy: calls still hit the
    real (in-memory) database, but call counts can be asserted on.
    """
    return MagicMock(wraps=UrlRepository(db_session))


def test_resolve_cache_hit_skips_repository_read(spy_repo, settings):
    service = UrlService(spy_repo, settings=settings)
    created = service.create_short_url(original_url="https://example.com/cached")
    spy_repo.get_by_code.reset_mock()  # ignore any lookups during creation

    first = service.resolve(created.code)  # cache miss -> 1 DB read
    second = service.resolve(created.code)  # cache hit -> 0 additional reads
    third = service.resolve(created.code)  # still a cache hit

    assert first == second == third == "https://example.com/cached"
    assert spy_repo.get_by_code.call_count == 1


def test_resolve_still_increments_access_count_on_cache_hits(spy_repo, settings):
    service = UrlService(spy_repo, settings=settings)
    created = service.create_short_url(original_url="https://example.com/counted")

    service.resolve(created.code)
    service.resolve(created.code)
    service.resolve(created.code)

    assert spy_repo.increment_access_count.call_count == 3
    assert service.get_metadata(created.code).access_count == 3


def test_resolve_cache_hit_still_honors_link_expiration(spy_repo, settings):
    """A cache entry can outlive the short URL's own expiration; the
    service must still reject it without needing a DB read to know that.
    """
    service = UrlService(spy_repo, settings=settings)
    future = datetime.now(UTC) + timedelta(hours=1)
    created = service.create_short_url(
        original_url="https://example.com/soon-expired", expires_at=future
    )
    service.resolve(created.code)  # populates the cache

    # Backdate expiry directly in the DB (simulating time passing) without
    # touching the cache, then confirm the cached entry's own expires_at
    # (captured at cache-set time) is what's enforced.
    cache = service._cache  # noqa: SLF001 - test needs to seed a pre-expired cache entry
    pre_expired = datetime.now(UTC) - timedelta(seconds=1)
    cache.set(created.code, "https://example.com/soon-expired", pre_expired)

    with pytest.raises(ShortUrlExpiredError):
        service.resolve(created.code)


def test_custom_cache_instance_is_used_when_provided(db_session, settings):
    cache = ShortUrlCache(maxsize=10, ttl_seconds=60)
    service = UrlService(UrlRepository(db_session), settings=settings, cache=cache)
    created = service.create_short_url(original_url="https://example.com/explicit-cache")

    service.resolve(created.code)

    assert cache.get(created.code) is not None
