"""Random short-code generation.

Codes are random base62 strings rather than an encoded auto-increment ID.
An encoded sequential ID (e.g. base62(row_id)) has no collisions by
construction, but it makes codes enumerable/guessable and leaks how many
URLs have been created (a real information-disclosure concern for a public
service) — a deliberate trade-off documented here and in the README.
"""

import secrets
import string

_ALPHABET = string.ascii_letters + string.digits  # base62


def generate_code(length: int) -> str:
    """Generates a cryptographically random base62 string of `length`.

    Uses `secrets` (not `random`) because codes are effectively bearer
    tokens for a URL — predictable codes would let an attacker enumerate
    other users' links.
    """
    return "".join(secrets.choice(_ALPHABET) for _ in range(length))
