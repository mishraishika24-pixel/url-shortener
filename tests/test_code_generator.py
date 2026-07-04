"""Unit tests for random short-code generation.

Verifies the two properties the rest of the system depends on: codes are
the expected length/alphabet (so they're URL-safe), and generation is
non-deterministic (so collisions are actually rare, not a hidden bug).
"""

import string

from app.services.code_generator import generate_code


def test_generate_code_has_requested_length():
    code = generate_code(7)

    assert len(code) == 7


def test_generate_code_uses_base62_alphabet_only():
    code = generate_code(50)
    allowed = set(string.ascii_letters + string.digits)

    assert set(code) <= allowed


def test_generate_code_is_random_across_calls():
    codes = {generate_code(7) for _ in range(50)}

    # 50 independently generated 7-char base62 codes colliding would
    # indicate a broken generator, not bad luck (62^7 possibilities).
    assert len(codes) == 50
