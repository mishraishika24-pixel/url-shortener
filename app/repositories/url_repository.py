"""Data access layer for short URLs.

This is the only file in the codebase that talks SQL. Concurrency safety
for both code generation and access-count tracking is enforced here at the
database level (unique constraint + atomic UPDATE) rather than in Python,
which is what makes it correct even with multiple app instances running
against the same database.
"""

from datetime import datetime

from sqlalchemy import func, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.short_url import ShortUrl


class UrlRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def create(
        self,
        *,
        code: str,
        original_url: str,
        is_custom_alias: bool,
        expires_at: datetime | None,
    ) -> ShortUrl:
        """Insert a new short URL row.

        Relies on the unique index on `code` to be the single source of
        truth for collisions: if another request has already inserted this
        exact code (custom alias race, or an astronomically unlucky random
        collision), the database rejects the second insert and raises
        IntegrityError. The caller (UrlService) decides what that means
        (retry with a new code, or surface a 409).
        """
        short_url = ShortUrl(
            code=code,
            original_url=original_url,
            is_custom_alias=is_custom_alias,
            expires_at=expires_at,
        )
        self._db.add(short_url)
        try:
            self._db.commit()
        except IntegrityError:
            self._db.rollback()
            raise
        self._db.refresh(short_url)
        return short_url

    def get_by_code(self, code: str) -> ShortUrl | None:
        return self._db.query(ShortUrl).filter(ShortUrl.code == code).one_or_none()

    def increment_access_count(self, code: str) -> None:
        """Atomically increments access_count in a single UPDATE statement.

        `access_count = access_count + 1` is evaluated by the database
        itself, not read-then-written by Python, so concurrent redirects
        for the same code can never lose an increment to a race condition.
        """
        stmt = (
            update(ShortUrl)
            .where(ShortUrl.code == code)
            .values(access_count=ShortUrl.access_count + 1)
        )
        self._db.execute(stmt)
        self._db.commit()

    def count(self) -> int:
        return self._db.query(func.count(ShortUrl.id)).scalar() or 0
