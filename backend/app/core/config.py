"""
Core configuration module for CivicStein.

All runtime settings are read from environment variables through a single
validated Settings object. No secrets appear in source code.

SECURITY: SUPABASE_SERVICE_KEY and SECRET_KEY are excluded from __repr__
and model_dump(). Never log, serialize or surface these values in any
client-facing output.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Application settings loaded from environment variables and .env file.

    Sensitive fields (SUPABASE_SERVICE_KEY, SECRET_KEY) are excluded from
    __repr__ and model_dump() to prevent accidental exposure in logs or
    debug output.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        # Do not raise on extra env vars — allows the environment to have
        # other variables without breaking startup.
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
    # Database — application async driver (asyncpg)
    # ------------------------------------------------------------------ #
    DATABASE_URL: str
    ALEMBIC_DATABASE_URL: str = ""
    # Used by pytest only; empty string means "use DATABASE_URL"
    TEST_DATABASE_URL: str = ""

    # ------------------------------------------------------------------ #
    # Database pool — configurable for Supabase connection modes.
    # Set DB_POOL_SIZE=0 for transaction-mode pooler (activates NullPool).
    # See .env.example for connection mode guidance.
    # ------------------------------------------------------------------ #
    DB_POOL_SIZE: int = 2
    DB_MAX_OVERFLOW: int = 3
    DB_POOL_TIMEOUT: int = 30
    DB_POOL_RECYCLE: int = 1800

    # ------------------------------------------------------------------ #
    # Supabase — required only when Storage features are used.
    # The health/liveness endpoint starts without these values.
    # ------------------------------------------------------------------ #
    SUPABASE_URL: str = ""
    SUPABASE_ANON_KEY: str = ""
    SUPABASE_SERVICE_KEY: str = ""  # NEVER log or include in responses

    # ------------------------------------------------------------------ #
    # Security
    # ------------------------------------------------------------------ #
    SECRET_KEY: str  # NEVER log or include in responses; required at startup

    # ------------------------------------------------------------------ #
    # CORS
    # ------------------------------------------------------------------ #
    FRONTEND_ORIGIN: str = "http://localhost:5173"
    # Raw comma-separated string; parsed to list[str] by field_validator
    ALLOWED_ORIGINS: str = ""

    # ------------------------------------------------------------------ #
    # Logging
    # ------------------------------------------------------------------ #
    # Overrides the APP_ENV-derived log level when set
    LOG_LEVEL: str = ""

    # ------------------------------------------------------------------ #
    # AI provider credentials — optional; not validated at foundation startup.
    # Validated only when the AI pipeline module is loaded (future spec).
    # ------------------------------------------------------------------ #
    GROQ_API_KEY: str = ""
    GEMINI_API_KEY: str = ""

    # ------------------------------------------------------------------ #
    # Validators
    # ------------------------------------------------------------------ #

    @field_validator("DATABASE_URL")
    @classmethod
    def validate_database_url_scheme(cls, v: str) -> str:
        if not v.startswith("postgresql+asyncpg://"):
            raise ValueError(
                "DATABASE_URL must use the postgresql+asyncpg:// scheme. "
                f"Received: {v[:40]}..."
            )
        return v

    @field_validator("ALLOWED_ORIGINS", mode="before")
    @classmethod
    def parse_allowed_origins(cls, v: Any) -> Any:
        # Leave as-is; computed list built in model_validator below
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

        # Store as deduplicated list on the private attribute
        seen: list[str] = []
        for p in parts:
            if p not in seen:
                seen.append(p)
        # Use object.__setattr__ because pydantic models are immutable after
        # validation when using model_config frozen=True — but we're not
        # frozen, so direct assignment is fine.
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

    # ------------------------------------------------------------------ #
    # Security: mask sensitive fields in repr
    # ------------------------------------------------------------------ #

    def __repr__(self) -> str:
        safe_fields = []
        sensitive = {"SUPABASE_SERVICE_KEY", "SECRET_KEY"}
        for name, value in self.__dict__.items():
            if name.startswith("_"):
                continue
            if name in sensitive:
                safe_fields.append(f"{name}='[REDACTED]'")
            else:
                safe_fields.append(f"{name}={value!r}")
        return f"Settings({', '.join(safe_fields)})"

    def model_dump(self, **kwargs: Any) -> dict[str, Any]:
        """Exclude sensitive fields from serialization by default."""
        exclude = kwargs.pop("exclude", None) or set()
        if isinstance(exclude, set):
            exclude = exclude | {"SUPABASE_SERVICE_KEY", "SECRET_KEY"}
        else:
            exclude = {"SUPABASE_SERVICE_KEY", "SECRET_KEY"}
        return super().model_dump(exclude=exclude, **kwargs)


@lru_cache
def get_settings() -> Settings:
    """
    Return the cached Settings singleton.

    Tests can reset the cache with get_settings.cache_clear() before
    patching environment variables or the Settings class.
    """
    return Settings()
