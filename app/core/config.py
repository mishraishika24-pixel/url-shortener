"""Environment-based application configuration.

A single Settings object is the source of truth for every tunable value.
Using pydantic-settings means values are validated at startup (fail fast)
rather than surfacing as a confusing error deep in a request handler.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # General
    app_name: str = "url-shortener"
    environment: str = "development"
    log_level: str = "INFO"

    # Database
    database_url: str = "postgresql+psycopg2://postgres:postgres@localhost:5432/urlshortener"

    # Short code generation
    short_code_length: int = 7
    max_generation_attempts: int = 5

    # URL validation
    max_url_length: int = 2048

    # Cache
    cache_max_size: int = 10_000
    cache_ttl_seconds: int = 300

    # Base URL used to build the fully-qualified short link returned to clients
    base_url: str = "http://localhost:8000"


@lru_cache
def get_settings() -> Settings:
    """Cached settings accessor.

    lru_cache gives us a process-wide singleton without any global mutable
    state, and keeps Settings() trivially overridable in tests via
    dependency overrides or by clearing the cache.
    """
    return Settings()
