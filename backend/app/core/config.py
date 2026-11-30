"""
Core configuration module for CivicStein.

All runtime settings are read from environment variables through a single
validated Settings object. No secrets appear in source code.

SECURITY: Sensitive fields use Pydantic SecretStr so their values are
masked in repr() and never appear in serialized output unless explicitly
unwrapped with .get_secret_value().

Fields treated as secrets:
  - SECRET_KEY            — required; used for token signing (auth spec)
  - SUPABASE_SERVICE_KEY  — optional; required only for Storage operations
  - DATABASE_URL          — contains credentials; masked in repr
  - ALEMBIC_DATABASE_URL  — contains credentials; masked in repr
  - GROQ_API_KEY          — optional; masked in repr
  - GEMINI_API_KEY        — optional; masked in repr
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Application settings loaded from environment variables and .env file.

    Call get_settings() to obtain the cached singleton.
    Use .get_secret_value() to unwrap SecretStr fields where their value
    is genuinely needed (e.g. passing a credential to an SDK).
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        # Accept extra env vars without raising; avoids breakage on
        # Windows systems where the environment may have many system vars.
        extra="ignore",
    )

    # ------------------------------------------------------------------ #
    # Application identity
    # ------------------------------------------------------------------ #
    APP_NAME: str = "CivicStein"
    APP_VERSION: str = "0.1.0"
    APP_ENV: Literal["development", "staging", "production"] = "development"
    DEBUG: bool = False

    # ------------------------------------------------------------------ #
    # Database — application async driver (asyncpg).
    # SecretStr masks the password in repr and model_dump.
    # Unwrap with DATABASE_URL.get_secret_value() where the raw URL is needed.
    # ------------------------------------------------------------------ #
    DATABASE_URL: SecretStr
    # Psycopg 3 URL for Alembic migrations; derived from DATABASE_URL if absent.
    # Obtain the exact hostname, username and port from your Supabase project's
    # Connect dialog — do not guess or construct these values.
    ALEMBIC_DATABASE_URL: SecretStr = SecretStr("")
    # Used by pytest only. Must be set explicitly; never falls back to DATABASE_URL.
    TEST_DATABASE_URL: SecretStr = SecretStr("")

    # ------------------------------------------------------------------ #
    # Database pool — configurable for Supabase connection modes.
    # DB_POOL_SIZE=0  → NullPool (transaction-mode pooler)
    # DB_POOL_SIZE=2  → standard pool (direct or session pooler, default)
    # ------------------------------------------------------------------ #
    DB_POOL_SIZE: int = 2
    DB_MAX_OVERFLOW: int = 3
    DB_POOL_TIMEOUT: int = 30
    DB_POOL_RECYCLE: int = 1800

    # ------------------------------------------------------------------ #
    # Supabase — optional at startup; required only when Storage is used.
    # The /health and /ready endpoints start without these values.
    # ------------------------------------------------------------------ #
    SUPABASE_URL: str = ""
    SUPABASE_ANON_KEY: str = ""
    SUPABASE_SERVICE_KEY: SecretStr = SecretStr("")  # NEVER log or expose

    # ------------------------------------------------------------------ #
    # Security — required at startup.
    # ------------------------------------------------------------------ #
    SECRET_KEY: SecretStr  # NEVER log or expose

    # ------------------------------------------------------------------ #
    # CORS
    # ------------------------------------------------------------------ #
    FRONTEND_ORIGIN: str = "http://localhost:5173"
    ALLOWED_ORIGINS: str = ""  # comma-separated; parsed to list in model_validator

    # ------------------------------------------------------------------ #
    # Logging
    # ------------------------------------------------------------------ #
    LOG_LEVEL: str = ""  # overrides APP_ENV-derived level when set

    # ------------------------------------------------------------------ #
    # AI provider credentials — optional; not validated at foundation startup.
    # Validated only when the AI pipeline module is loaded (future spec).
    # ------------------------------------------------------------------ #
    GROQ_API_KEY: SecretStr = SecretStr("")
    GEMINI_API_KEY: SecretStr = SecretStr("")

    # ------------------------------------------------------------------ #
    # Validators
    # ------------------------------------------------------------------ #

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def validate_database_url_scheme(cls, v: Any) -> Any:
        raw = v.get_secret_value() if hasattr(v, "get_secret_value") else str(v)
        if not raw.startswith("postgresql+asyncpg://"):
            raise ValueError(
                "DATABASE_URL must use the postgresql+asyncpg:// scheme. "
                "Check your .env file. The value you provided uses a different scheme."
            )
        return v

    @field_validator("DB_POOL_SIZE")
    @classmethod
    def validate_pool_size(cls, v: int) -> int:
        if v < 0:
            raise ValueError("DB_POOL_SIZE must be 0 (NullPool) or a positive integer.")
        return v

    @field_validator("DB_POOL_TIMEOUT")
    @classmethod
    def validate_pool_timeout(cls, v: int) -> int:
        if v < 1:
            raise ValueError("DB_POOL_TIMEOUT must be at least 1 second.")
        return v

    @model_validator(mode="after")
    def build_origins_list(self) -> "Settings":
        """
        Merge FRONTEND_ORIGIN and the comma-separated ALLOWED_ORIGINS string
        into a deduplicated list. In development mode, localhost origins are
        always included.
        """
        raw = self.ALLOWED_ORIGINS or ""
        parts = [o.strip() for o in raw.split(",") if o.strip()]
        parts.append(self.FRONTEND_ORIGIN)

        if self.APP_ENV == "development":
            parts.extend(["http://localhost:5173", "http://localhost:3000"])

        seen: list[str] = []
        for p in parts:
            if p not in seen:
                seen.append(p)
        self._origins_list = seen
        return self

    # ------------------------------------------------------------------ #
    # Computed properties
    # ------------------------------------------------------------------ #

    @property
    def allowed_origins_list(self) -> list[str]:
        """Return the computed, deduplicated list of allowed CORS origins."""
        return getattr(self, "_origins_list", [self.FRONTEND_ORIGIN])

    @property
    def effective_log_level(self) -> str:
        """Return the log level, using APP_ENV as a fallback."""
        if self.LOG_LEVEL:
            return self.LOG_LEVEL.upper()
        return "DEBUG" if self.APP_ENV == "development" else "INFO"

    @property
    def database_url(self) -> str:
        """Return the raw DATABASE_URL string for engine construction."""
        return self.DATABASE_URL.get_secret_value()

    @property
    def alembic_database_url(self) -> str:
        """
        Return the synchronous database URL for Alembic (Psycopg 3 scheme).

        Preference order:
          1. ALEMBIC_DATABASE_URL if explicitly set and non-empty.
          2. DATABASE_URL with '+asyncpg' replaced by '+psycopg'.
        """
        explicit = self.ALEMBIC_DATABASE_URL.get_secret_value()
        if explicit:
            return explicit
        return self.database_url.replace("postgresql+asyncpg://", "postgresql+psycopg://")

    @property
    def supabase_service_key(self) -> str:
        """Return the raw SUPABASE_SERVICE_KEY string. Use only where required."""
        return self.SUPABASE_SERVICE_KEY.get_secret_value()

    @property
    def secret_key(self) -> str:
        """Return the raw SECRET_KEY string. Use only where required."""
        return self.SECRET_KEY.get_secret_value()


@lru_cache
def get_settings() -> Settings:
    """
    Return the cached Settings singleton.

    Tests must call get_settings.cache_clear() before patching the
    environment and after restoring it, to avoid stale cached values
    bleeding across test cases.

    NOTE on Windows: system-level environment variables take precedence
    over .env file values when both are present. If a variable like
    GROQ_API_KEY is set at the OS level it will override the .env value.
    Set the variable explicitly in the test environment or use
    unittest.mock.patch.dict(os.environ, ...) to control values in tests.
    """
    return Settings()
