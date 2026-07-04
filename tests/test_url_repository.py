"""Tests for UrlRepository, focused on the two DB-level guarantees the
rest of the system relies on: the unique constraint on `code` rejecting
duplicates, and the atomic UPDATE for access-count increments.
"""

import pytest
from sqlalchemy.exc import IntegrityError

from app.repositories.url_repository import UrlRepository


@pytest.fixture
def repo(db_session):
    return UrlRepository(db_session)


def test_create_and_get_by_code(repo):
    created = repo.create(
        code="abc1234", original_url="https://example.com", is_custom_alias=False, expires_at=None
    )

    fetched = repo.get_by_code("abc1234")

    assert fetched is not None
    assert fetched.id == created.id
    assert fetched.original_url == "https://example.com"


def test_get_by_code_returns_none_when_missing(repo):
    assert repo.get_by_code("missing") is None


def test_create_duplicate_code_raises_integrity_error(repo):
    repo.create(
        code="dup", original_url="https://example.com/1", is_custom_alias=False, expires_at=None
    )

    with pytest.raises(IntegrityError):
        repo.create(
            code="dup",
            original_url="https://example.com/2",
            is_custom_alias=False,
            expires_at=None,
        )


def test_increment_access_count_is_atomic_per_call(repo):
    repo.create(
        code="ctr", original_url="https://example.com", is_custom_alias=False, expires_at=None
    )

    for _ in range(5):
        repo.increment_access_count("ctr")

    assert repo.get_by_code("ctr").access_count == 5
