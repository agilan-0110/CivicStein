"""
Tests for the core security utilities.

Verifies token generation, hashing and password operations without
any network calls or database connections.
"""

from __future__ import annotations

import pytest

from app.core.security import (
    generate_secure_token,
    hash_password,
    hash_token,
    verify_password,
)


def test_generate_secure_token_default_length() -> None:
    """32 bytes of URL-safe base64 → 43 characters (no padding)."""
    token = generate_secure_token()
    assert len(token) == 43


def test_generate_secure_token_uniqueness() -> None:
    tokens = {generate_secure_token() for _ in range(20)}
    assert len(tokens) == 20, "Tokens should be unique"


def test_generate_secure_token_custom_length() -> None:
    # 16 bytes → 22 characters
    token = generate_secure_token(nbytes=16)
    assert len(token) == 22


def test_generate_secure_token_url_safe() -> None:
    token = generate_secure_token()
    # URL-safe base64 uses only A-Z, a-z, 0-9, - and _
    assert all(c in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for c in token)


def test_hash_token_length() -> None:
    digest = hash_token("some-token-value")
    assert len(digest) == 64  # SHA-256 hex digest


def test_hash_token_is_deterministic() -> None:
    token = "deterministic-test-token"
    assert hash_token(token) == hash_token(token)


def test_hash_token_different_inputs_differ() -> None:
    assert hash_token("token-a") != hash_token("token-b")


def test_hash_password_produces_argon2_hash() -> None:
    hashed = hash_password("my-password")
    assert hashed.startswith("$argon2")


def test_verify_password_correct() -> None:
    hashed = hash_password("correct-password")
    assert verify_password("correct-password", hashed) is True


def test_verify_password_wrong() -> None:
    hashed = hash_password("correct-password")
    assert verify_password("wrong-password", hashed) is False


def test_hash_password_different_hashes_same_input() -> None:
    """Argon2 uses a random salt, so identical inputs produce different hashes."""
    h1 = hash_password("same-password")
    h2 = hash_password("same-password")
    assert h1 != h2
    # But both should verify correctly
    assert verify_password("same-password", h1)
    assert verify_password("same-password", h2)
