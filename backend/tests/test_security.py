"""
Tests for core security utilities.

Covers:
  - generate_secure_token: entropy, URL-safety, uniqueness
  - hash_token: SHA-256 length, determinism, collision resistance
  - hash_password / verify_password: Argon2id correctness
  - verify_password: malformed hash returns False (not an exception)
  - SecretStr fields in Settings are masked in repr and model_dump
"""

from __future__ import annotations

import pytest

from app.core.security import (
    generate_secure_token,
    hash_password,
    hash_token,
    verify_password,
)


# ------------------------------------------------------------------ #
# Token generation
# ------------------------------------------------------------------ #

def test_generate_token_default_is_43_chars() -> None:
    """32 raw bytes → 43 URL-safe base64 characters (no padding)."""
    assert len(generate_secure_token()) == 43


def test_generate_token_is_url_safe() -> None:
    token = generate_secure_token()
    allowed = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")
    assert all(c in allowed for c in token)


def test_generate_token_unique() -> None:
    tokens = {generate_secure_token() for _ in range(50)}
    assert len(tokens) == 50


def test_generate_token_custom_length() -> None:
    # 16 bytes → 22 chars
    assert len(generate_secure_token(nbytes=48)) == 64


def test_generate_token_minimum_entropy() -> None:
    """Default token is 32 bytes = 256 bits, meeting the ≥256-bit requirement."""
    import base64

    token = generate_secure_token()
    padded = token + "=" * (-len(token) % 4)
    assert len(base64.urlsafe_b64decode(padded)) == 32


def test_generate_token_rejects_less_than_32_bytes() -> None:
    import pytest

    with pytest.raises(ValueError, match="32 random bytes"):
        generate_secure_token(nbytes=31)



# ------------------------------------------------------------------ #
# Token hashing
# ------------------------------------------------------------------ #

def test_hash_token_is_64_hex_chars() -> None:
    assert len(hash_token("any-token")) == 64


def test_hash_token_deterministic() -> None:
    t = "stable-value"
    assert hash_token(t) == hash_token(t)


def test_hash_token_different_inputs_differ() -> None:
    assert hash_token("a") != hash_token("b")


def test_hash_token_known_value() -> None:
    import hashlib
    value = "known-test-token"
    expected = hashlib.sha256(value.encode()).hexdigest()
    assert hash_token(value) == expected


# ------------------------------------------------------------------ #
# Password hashing
# ------------------------------------------------------------------ #

def test_hash_password_produces_argon2_prefix() -> None:
    assert hash_password("my-password").startswith("$argon2")


def test_verify_password_correct_returns_true() -> None:
    hashed = hash_password("correct")
    assert verify_password("correct", hashed) is True


def test_verify_password_wrong_returns_false() -> None:
    hashed = hash_password("correct")
    assert verify_password("wrong", hashed) is False


def test_verify_password_malformed_hash_returns_false() -> None:
    """A malformed hash string must return False, not raise an exception."""
    assert verify_password("any-password", "not-a-valid-argon2-hash") is False


def test_verify_password_empty_hash_returns_false() -> None:
    assert verify_password("any-password", "") is False


def test_hash_password_uses_random_salt() -> None:
    """Same input, two different hashes (random salt)."""
    h1 = hash_password("same")
    h2 = hash_password("same")
    assert h1 != h2
    assert verify_password("same", h1)
    assert verify_password("same", h2)


# ------------------------------------------------------------------ #
# Settings secret protection
# ------------------------------------------------------------------ #

def test_settings_repr_masks_secret_key(patched_env) -> None:
    from app.core.config import get_settings
    get_settings.cache_clear()
    s = get_settings()
    r = repr(s)
    # The raw secret key value must not appear in repr
    assert s.secret_key not in r
    # The masked placeholder must appear
    assert "**" in r or "SECRET_KEY" in r


def test_settings_repr_masks_supabase_service_key(patched_env) -> None:
    import os
    from unittest.mock import patch
    from app.core.config import get_settings
    env_with_key = {**os.environ, "SUPABASE_SERVICE_KEY": "real-service-key-value"}
    with patch.dict(os.environ, env_with_key):
        get_settings.cache_clear()
        s = get_settings()
        r = repr(s)
        assert "real-service-key-value" not in r
    get_settings.cache_clear()


def test_settings_model_dump_excludes_secret_key(patched_env) -> None:
    from app.core.config import get_settings
    get_settings.cache_clear()
    s = get_settings()
    dumped = s.model_dump()
    # SecretStr fields serialize to '**********' in Pydantic v2 by default.
    # Confirm the raw value is not present.
    raw = s.secret_key
    assert raw not in str(dumped)


def test_database_url_not_in_repr(patched_env) -> None:
    """DATABASE_URL contains credentials and must not appear in repr."""
    from app.core.config import get_settings
    get_settings.cache_clear()
    s = get_settings()
    r = repr(s)
    # The password portion of the URL must not be visible
    assert "test:test" not in r
