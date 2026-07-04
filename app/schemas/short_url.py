"""Pydantic request/response models — the API's public contract.

Format validation (URL shape, alias charset/length, reserved words) lives
here because it's cheap, synchronous, and doesn't need the database; it
runs before a request ever reaches the service layer, so obviously bad
input is rejected with 422 instead of wasting a DB round trip.
"""

import re
from datetime import datetime

from pydantic import AnyUrl, BaseModel, Field, field_validator

# Routes FastAPI already owns; allowing these as aliases would make the
# resulting short link permanently unreachable (the catch-all /{code}
# redirect route is registered last, so these paths never reach it).
RESERVED_ALIASES = frozenset(
    {"health", "ready", "docs", "openapi.json", "redoc", "api", "favicon.ico"}
)

ALIAS_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")


class CreateShortUrlRequest(BaseModel):
    url: AnyUrl = Field(..., description="The long URL to shorten.")
    custom_alias: str | None = Field(
        default=None,
        min_length=3,
        max_length=32,
        description="Optional user-requested alias instead of a generated code.",
    )
    expires_in_minutes: int | None = Field(
        default=None,
        gt=0,
        description="Optional TTL in minutes after which the link stops redirecting.",
    )

    @field_validator("custom_alias")
    @classmethod
    def validate_alias(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if not ALIAS_PATTERN.match(value):
            raise ValueError("custom_alias may only contain letters, digits, '-' and '_'")
        if value.lower() in RESERVED_ALIASES:
            raise ValueError(f"'{value}' is a reserved word and cannot be used as an alias")
        return value


class ShortUrlResponse(BaseModel):
    code: str
    short_url: str
    original_url: str
    is_custom_alias: bool
    created_at: datetime
    expires_at: datetime | None


class ShortUrlMetadataResponse(BaseModel):
    code: str
    short_url: str
    original_url: str
    is_custom_alias: bool
    access_count: int
    created_at: datetime
    expires_at: datetime | None
