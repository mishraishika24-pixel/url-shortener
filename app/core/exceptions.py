"""Domain-level exceptions.

Services raise these instead of HTTPException so business logic stays
transport-agnostic (it doesn't know or care it's being called from HTTP).
A centralized handler in app/api/error_handlers.py maps each of these to
the appropriate HTTP status code.
"""


class DomainError(Exception):
    """Base class for all expected, handled domain errors."""


class AliasConflictError(DomainError):
    """Raised when a requested custom alias is already taken."""

    def __init__(self, alias: str) -> None:
        self.alias = alias
        super().__init__(f"Alias '{alias}' is already in use")


class ShortUrlNotFoundError(DomainError):
    """Raised when a short code does not exist."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(f"Short URL '{code}' was not found")


class ShortUrlExpiredError(DomainError):
    """Raised when a short code exists but has passed its expiration time."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(f"Short URL '{code}' has expired")


class CodeGenerationExhaustedError(DomainError):
    """Raised when random code generation fails to find a free code after
    the configured number of attempts (astronomically unlikely at 62^7, but
    handled explicitly rather than looping forever or crashing unhandled).
    """

    def __init__(self, attempts: int) -> None:
        self.attempts = attempts
        super().__init__(f"Failed to generate a unique short code after {attempts} attempts")
