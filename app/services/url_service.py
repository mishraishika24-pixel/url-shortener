"""Business logic for creating and resolving short URLs.

This is where the two concurrency-sensitive rules the spec calls out
live: (1) two requests racing to claim the same custom alias must result
in exactly one winner, and (2) a redirect's access-count increment must
never be lost under concurrent hits. Both are delegated to the database
(unique constraint, atomic UPDATE) rather than solved with in-process
locks, so correctness holds even across multiple app instances.
"""

import logging
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError

from app.core.config import Settings, get_settings
from app.core.exceptions import (
    AliasConflictError,
    CodeGenerationExhaustedError,
    ShortUrlExpiredError,
    ShortUrlNotFoundError,
)
from app.models.short_url import ShortUrl
from app.repositories.url_repository import UrlRepository
from app.services.cache import ShortUrlCache
from app.services.code_generator import generate_code

logger = logging.getLogger("app.url_service")


def _is_expired(expires_at: datetime | None) -> bool:
    if expires_at is None:
        return False
    # SQLite (used in tests) doesn't round-trip timezone info, so a naive
    # datetime read back from the DB is treated as UTC rather than raising
    # a "can't compare naive and aware datetimes" error.
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    return expires_at < datetime.now(UTC)


class UrlService:
    def __init__(
        self,
        repository: UrlRepository,
        settings: Settings | None = None,
        cache: ShortUrlCache | None = None,
    ) -> None:
        self._repo = repository
        self._settings = settings or get_settings()
        # Deliberately `is None`, not `or`: ShortUrlCache defines __len__,
        # so a freshly constructed (empty) cache is falsy and `or` would
        # silently replace a valid empty cache passed in by the caller.
        self._cache = (
            cache
            if cache is not None
            else ShortUrlCache(
                maxsize=self._settings.cache_max_size, ttl_seconds=self._settings.cache_ttl_seconds
            )
        )

    def create_short_url(
        self,
        *,
        original_url: str,
        custom_alias: str | None = None,
        expires_at: datetime | None = None,
    ) -> ShortUrl:
        if custom_alias:
            return self._create_with_alias(original_url, custom_alias, expires_at)
        return self._create_with_generated_code(original_url, expires_at)

    def _create_with_alias(
        self, original_url: str, alias: str, expires_at: datetime | None
    ) -> ShortUrl:
        try:
            return self._repo.create(
                code=alias, original_url=original_url, is_custom_alias=True, expires_at=expires_at
            )
        except IntegrityError:
            # The unique index on `code` is what actually arbitrates the
            # race: if two requests for the same alias commit concurrently,
            # exactly one succeeds and the other lands here.
            logger.info("alias_conflict", extra={"alias": alias})
            raise AliasConflictError(alias) from None

    def _create_with_generated_code(
        self, original_url: str, expires_at: datetime | None
    ) -> ShortUrl:
        max_attempts = self._settings.max_generation_attempts
        for attempt in range(1, max_attempts + 1):
            code = generate_code(self._settings.short_code_length)
            try:
                return self._repo.create(
                    code=code,
                    original_url=original_url,
                    is_custom_alias=False,
                    expires_at=expires_at,
                )
            except IntegrityError:
                # Collision probability at 62^7 codes is negligible; a
                # retry loop (bounded, not infinite) is simpler and safer
                # than trying to pre-check availability, which would still
                # need to handle the race at insert time anyway.
                logger.warning("code_collision_retry", extra={"attempt": attempt, "code": code})
                continue
        raise CodeGenerationExhaustedError(max_attempts)

    def resolve(self, code: str) -> str:
        """Look up the target URL for a redirect and record the hit.

        Returns just the original URL (not the full ShortUrl row) because
        that's all a cache hit can cheaply provide — the redirect route
        doesn't need anything else. Raises if the code doesn't exist or
        has expired; the caller never sees an inactive link as "found".
        """
        cached = self._cache.get(code)
        if cached is not None:
            if _is_expired(cached.expires_at):
                # The cache entry itself hasn't hit its TTL yet, but the
                # link's own expiration has passed; treat it as gone and
                # evict it so it isn't served again before the TTL clears it.
                self._cache.invalidate(code)
                raise ShortUrlExpiredError(code)
            self._repo.increment_access_count(code)
            return cached.original_url

        short_url = self._repo.get_by_code(code)
        if short_url is None:
            raise ShortUrlNotFoundError(code)
        if _is_expired(short_url.expires_at):
            raise ShortUrlExpiredError(code)
        self._repo.increment_access_count(code)
        self._cache.set(code, short_url.original_url, short_url.expires_at)
        return short_url.original_url

    def get_metadata(self, code: str) -> ShortUrl:
        """Returns metadata for a code regardless of expiration.

        Assumption: metadata (creation time, access count so far) remains
        inspectable after expiry — only redirection stops working. This is
        called out explicitly in the README as a documented assumption.
        """
        short_url = self._repo.get_by_code(code)
        if short_url is None:
            raise ShortUrlNotFoundError(code)
        return short_url
