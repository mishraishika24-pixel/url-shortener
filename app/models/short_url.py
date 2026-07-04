"""ORM model for a shortened URL.

One table is sufficient for this problem: creation, redirection, and
metadata all read/write the same row, and there is no relational data
(e.g. per-user ownership) required by the spec. Splitting this into
multiple tables now would be premature normalization.
"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ShortUrl(Base):
    __tablename__ = "short_urls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # Unique + indexed: this is the column the hot redirect path looks up by,
    # and the DB-level uniqueness constraint is what makes concurrent
    # creation requests for the same code/alias safe (see UrlService).
    code: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)

    original_url: Mapped[str] = mapped_column(String(2048), nullable=False)

    is_custom_alias: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    access_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
