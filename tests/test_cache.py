"""Unit tests for ShortUrlCache.

A fake timer is injected instead of sleeping in real time, so TTL
expiration is tested deterministically and instantly.
"""

from datetime import UTC, datetime

from app.services.cache import ShortUrlCache


class FakeTimer:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_set_then_get_returns_cached_entry():
    cache = ShortUrlCache(maxsize=10, ttl_seconds=60)

    cache.set("abc123", "https://example.com", expires_at=None)
    entry = cache.get("abc123")

    assert entry is not None
    assert entry.original_url == "https://example.com"


def test_get_returns_none_for_missing_key():
    cache = ShortUrlCache(maxsize=10, ttl_seconds=60)

    assert cache.get("missing") is None


def test_invalidate_removes_entry():
    cache = ShortUrlCache(maxsize=10, ttl_seconds=60)
    cache.set("abc123", "https://example.com", expires_at=None)

    cache.invalidate("abc123")

    assert cache.get("abc123") is None


def test_entry_expires_after_ttl_elapses():
    timer = FakeTimer()
    cache = ShortUrlCache(maxsize=10, ttl_seconds=5, timer=timer)
    cache.set("abc123", "https://example.com", expires_at=None)

    timer.now += 10  # advance past the 5-second TTL

    assert cache.get("abc123") is None


def test_maxsize_evicts_least_recently_used_entry():
    cache = ShortUrlCache(maxsize=2, ttl_seconds=60)
    cache.set("a", "https://example.com/a", expires_at=None)
    cache.set("b", "https://example.com/b", expires_at=None)

    cache.set("c", "https://example.com/c", expires_at=None)  # evicts "a"

    assert cache.get("a") is None
    assert cache.get("c") is not None
    assert len(cache) == 2


def test_cached_entry_stores_expiration_metadata():
    expires_at = datetime(2030, 1, 1, tzinfo=UTC)
    cache = ShortUrlCache(maxsize=10, ttl_seconds=60)

    cache.set("abc123", "https://example.com", expires_at=expires_at)

    assert cache.get("abc123").expires_at == expires_at
