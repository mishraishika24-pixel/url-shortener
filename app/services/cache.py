"""In-process TTL cache for the redirect hot path.

A short URL's (code -> original_url) mapping is immutable once created, so
it's safe to cache aggressively. An in-process `cachetools.TTLCache` is
chosen over Redis because it satisfies "basic caching logic" with zero
extra infrastructure to run/deploy/monitor for this exercise.

Trade-off (documented, not hidden): this cache is per-process. Running
multiple app instances behind a load balancer means each instance has its
own cache, so a cold instance still hits the database on its first request
for a given code, and cache hit rates are lower than with a single shared
cache. If this needed to scale horizontally with a high hit rate, the fix
is to swap this class's internals for a Redis-backed implementation behind
the same get/set/invalidate interface — nothing above this layer would
need to change.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from cachetools import TTLCache


@dataclass(frozen=True)
class CachedShortUrl:
    original_url: str
    expires_at: datetime | None


class ShortUrlCache:
    def __init__(
        self,
        maxsize: int,
        ttl_seconds: int,
        timer: Callable[[], float] = time.monotonic,
    ) -> None:
        # `timer` is injectable so tests can simulate TTL expiry
        # deterministically instead of sleeping in real time.
        self._cache: TTLCache = TTLCache(maxsize=maxsize, ttl=ttl_seconds, timer=timer)

    def get(self, code: str) -> CachedShortUrl | None:
        return self._cache.get(code)

    def set(self, code: str, original_url: str, expires_at: datetime | None) -> None:
        self._cache[code] = CachedShortUrl(original_url=original_url, expires_at=expires_at)

    def invalidate(self, code: str) -> None:
        self._cache.pop(code, None)

    def __len__(self) -> int:
        return len(self._cache)
