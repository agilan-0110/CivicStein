"""
Tests for the Settings configuration model.

Covers:
  - DATABASE_URL scheme validation
  - Missing required fields raise ValidationError
  - ALEMBIC_DATABASE_URL derivation from DATABASE_URL
  - ALLOWED_ORIGINS list construction
  - Secret fields are masked in repr and model_dump
  - AI and Storage credentials are optional (no startup failure)
"""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest
from pydantic import ValidationError


def _make_settings(**overrides):
    """
    Construct a Settings instance with only the specified values.
    Uses clear=True so that no system-level OS variables bleed in.
    """
    base = {
        "DATABASE_URL": "postgresql+asyncpg://u:p@localhost:5432/db",
        "SECRET_KEY": "a-secret-key-that-is-long-enough-for-tests",
    }
    base.update(overrides)
    from app.core.config import Settings
    env = {k: str(v) for k, v in base.items()}
    with patch.dict(os.environ, env, clear=True):
        return Settings(_env_file=None)  # skip .env file for full isolation


def test_database_url_wrong_scheme_raises() -> None:
    with pytest.raises(ValidationError) as exc_info:
        _make_settings(DATABASE_URL="postgresql://u:p@localhost:5432/db")
    assert "postgresql+asyncpg" in str(exc_info.value)


def test_database_url_asyncpg_scheme_accepted() -> None:
    s = _make_settings()
    assert s.database_url.startswith("postgresql+asyncpg://")


def test_missing_database_url_raises() -> None:
    from app.core.config import Settings
    with patch.dict(os.environ, {"SECRET_KEY": "test-key"}, clear=True):
        with pytest.raises((ValidationError, Exception)):
            Settings(_env_file=None)


def test_missing_secret_key_raises() -> None:
    from app.core.config import Settings
    with patch.dict(
        os.environ,
        {"DATABASE_URL": "postgresql+asyncpg://u:p@localhost/db"},
        clear=True,
    ):
        with pytest.raises((ValidationError, Exception)):
            Settings(_env_file=None)


def test_alembic_url_derived_from_database_url() -> None:
    s = _make_settings()
    assert s.alembic_database_url.startswith("postgresql+psycopg://")


def test_alembic_url_explicit_takes_precedence() -> None:
    s = _make_settings(
        ALEMBIC_DATABASE_URL="postgresql+psycopg://u:p@localhost:5432/db"
    )
    assert s.alembic_database_url == "postgresql+psycopg://u:p@localhost:5432/db"


def test_allowed_origins_includes_frontend_origin() -> None:
    s = _make_settings(FRONTEND_ORIGIN="https://myapp.example.com")
    assert "https://myapp.example.com" in s.allowed_origins_list


def test_allowed_origins_development_includes_localhost() -> None:
    s = _make_settings(APP_ENV="development")
    assert "http://localhost:5173" in s.allowed_origins_list
    assert "http://localhost:3000" in s.allowed_origins_list


def test_allowed_origins_no_duplicates() -> None:
    s = _make_settings(
        FRONTEND_ORIGIN="http://localhost:5173",
        ALLOWED_ORIGINS="http://localhost:5173,http://localhost:3000",
    )
    seen = set()
    for origin in s.allowed_origins_list:
        assert origin not in seen, f"Duplicate origin: {origin}"
        seen.add(origin)


def test_ai_credentials_optional_at_startup() -> None:
    """GROQ_API_KEY and GEMINI_API_KEY absent → no ValidationError."""
    s = _make_settings()
    assert s.GROQ_API_KEY.get_secret_value() == ""
    assert s.GEMINI_API_KEY.get_secret_value() == ""


def test_supabase_credentials_optional_at_startup() -> None:
    """Supabase keys absent → no ValidationError."""
    s = _make_settings()
    assert s.SUPABASE_URL == ""
    assert s.supabase_service_key == ""


def test_secret_key_not_in_repr() -> None:
    s = _make_settings(SECRET_KEY="super-secret-repr-test")
    assert "super-secret-repr-test" not in repr(s)


def test_database_url_password_not_in_repr() -> None:
    s = _make_settings(DATABASE_URL="postgresql+asyncpg://user:my-db-password@localhost:5432/db")
    assert "my-db-password" not in repr(s)


def test_model_dump_excludes_secret_key() -> None:
    s = _make_settings(SECRET_KEY="secret-to-exclude")
    dumped = s.model_dump()
    assert "secret-to-exclude" not in str(dumped)


def test_pool_size_zero_accepted() -> None:
    """DB_POOL_SIZE=0 activates NullPool — must not raise."""
    s = _make_settings(DB_POOL_SIZE="0")
    assert s.DB_POOL_SIZE == 0


def test_pool_size_negative_raises() -> None:
    with pytest.raises((ValidationError, Exception)):
        _make_settings(DB_POOL_SIZE="-1")
