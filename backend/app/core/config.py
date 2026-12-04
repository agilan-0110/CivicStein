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

from collections.abc import Iterable
from functools import lru_cache
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict, SettingsError

PRIORITY_WEIGHT_TOLERANCE = 0.001  # Spec 07


def validate_priority_weights(
    weights: Iterable[float], tolerance: float = PRIORITY_WEIGHT_TOLERANCE
) -> None:
    """Spec 07: raise ValueError unless weights are non-negative and sum to 1 ± tolerance."""
    values = [float(w) for w in weights]
    if any(w < 0 for w in values):
        raise ValueError("Priority weights must be non-negative.")
    if abs(sum(values) - 1.0) > tolerance:
        raise ValueError("Priority weights must sum to 1 (within 0.001).")


def validate_band_thresholds(critical: float, high: float, moderate: float) -> None:
    """Spec 07: band thresholds must be strictly descending."""
    if not critical > high > moderate:
        raise ValueError("Priority band thresholds must be strictly descending.")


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
        hide_input_in_errors=True,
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
    # DB_POOL_SIZE=0  → NullPool
    # DB_POOL_SIZE=2  → standard pool (direct or session pooler, default)
    # ------------------------------------------------------------------ #
    DB_POOL_SIZE: int = Field(default=2, ge=0)
    DB_MAX_OVERFLOW: int = Field(default=3, ge=0)
    DB_POOL_TIMEOUT: int = Field(default=30, ge=1)
    DB_POOL_RECYCLE: int = Field(default=1800, ge=-1)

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
    PUBLIC_SANDBOX_ENABLED: bool = False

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
    # Authentication (Spec 02). All lifetimes are in seconds.
    # ------------------------------------------------------------------ #
    ACCESS_TOKEN_TTL_SECONDS: int = Field(default=900, ge=60, le=3600)
    REFRESH_TOKEN_TTL_SECONDS: int = Field(default=7 * 86400, ge=300)
    SESSION_ABSOLUTE_TTL_SECONDS: int = Field(default=30 * 86400, ge=300)
    ACTIVATION_TOKEN_TTL_SECONDS: int = Field(default=48 * 3600, ge=300)
    # Empty = environment default (development: not Secure, SameSite=Lax;
    # otherwise Secure, SameSite=None for the cross-origin Render deployment).
    COOKIE_SECURE: str = ""
    COOKIE_SAMESITE: str = ""
    LOGIN_MAX_ATTEMPTS_PER_EMAIL_IP: int = Field(default=5, ge=1)
    LOGIN_MAX_ATTEMPTS_PER_IP: int = Field(default=20, ge=1)
    LOGIN_WINDOW_SECONDS: int = Field(default=900, ge=60)
    REGISTRATION_MAX_PER_IP: int = Field(default=10, ge=1)
    REGISTRATION_WINDOW_SECONDS: int = Field(default=3600, ge=60)

    # ------------------------------------------------------------------ #
    # Citizen reporting and AI verification (Specs 03 and 04).
    # ------------------------------------------------------------------ #
    EVIDENCE_BUCKET: str = "complaint-evidence"
    SIGNED_URL_TTL_SECONDS: int = Field(default=300, ge=30, le=300)
    GUEST_REPORTS_MAX_PER_IP: int = Field(default=10, ge=1)
    GUEST_REPORTS_WINDOW_SECONDS: int = Field(default=3600, ge=60)
    WORKER_ENABLED: bool = True
    WORKER_POLL_SECONDS: float = Field(default=3.0, ge=0.5)
    JOB_LEASE_SECONDS: int = Field(default=300, ge=30)
    JOB_MAX_ATTEMPTS: int = Field(default=3, ge=1, le=10)
    AI_PROVIDER_TIMEOUT_SECONDS: float = Field(default=30.0, ge=5)
    GROQ_TRANSCRIPTION_MODEL: str = "whisper-large-v3"
    GROQ_TEXT_MODEL: str = "openai/gpt-oss-20b"
    # gemini-2.5-flash-lite is listed but returns 404 for new projects (checked 2026-12-03).
    GEMINI_VISION_MODEL: str = "gemini-3.5-flash-lite"

    # ------------------------------------------------------------------ #
    # Complaint correlation (Spec 05). Scores are heuristics, not probabilities.
    # ------------------------------------------------------------------ #
    # "fake" is a deterministic hash embedder for tests only; ignored in production.
    EMBEDDING_BACKEND: Literal["fastembed", "sentence-transformers", "fake"] = "fastembed"
    EMBEDDING_MODEL: str = "sentence-transformers/all-MiniLM-L6-v2"
    EMBEDDING_CACHE_DIR: str = ".cache/fastembed"
    CORRELATION_RADIUS_M: float = Field(default=100.0, gt=0, le=5000)
    CORRELATION_WINDOW_HOURS: float = Field(default=336.0, gt=0)
    CORRELATION_W_SPATIAL: float = Field(default=0.30, ge=0, le=1)
    CORRELATION_W_DEPENDENCY: float = Field(default=0.30, ge=0, le=1)
    CORRELATION_W_SEMANTIC: float = Field(default=0.25, ge=0, le=1)
    CORRELATION_W_TEMPORAL: float = Field(default=0.10, ge=0, le=1)
    CORRELATION_W_HISTORY: float = Field(default=0.05, ge=0, le=1)
    CORRELATION_RECORD_THRESHOLD: float = Field(default=0.30, ge=0, le=1)
    CORRELATION_PROPOSAL_THRESHOLD: float = Field(default=0.55, ge=0, le=1)
    CORRELATION_MIN_DEPENDENCY: float = Field(default=0.40, ge=0, le=1)
    CORRELATION_AUTO_THRESHOLD: float = Field(default=0.80, ge=0, le=1)
    CORRELATION_AUTO_MIN_CATEGORY_CONFIDENCE: float = Field(default=0.70, ge=0, le=1)
    CORRELATION_AUTO_MIN_CATEGORY_MARGIN: float = Field(default=0.20, ge=0, le=1)
    REPROCESS_MAX_PER_HOUR: int = Field(default=20, ge=1)

    # ------------------------------------------------------------------ #
    # Knowledge base, hybrid retrieval and graph (Spec 06).
    # Retrieval thresholds are fixed by design before evaluation, not tuned.
    # ------------------------------------------------------------------ #
    KNOWLEDGE_DIR: str = ""  # empty = repository `knowledge/` folder
    KNOWLEDGE_VECTOR_K: int = Field(default=12, ge=1, le=100)
    KNOWLEDGE_KEYWORD_K: int = Field(default=12, ge=1, le=100)
    KNOWLEDGE_RRF_K: int = Field(default=60, ge=1)
    KNOWLEDGE_RESULT_LIMIT: int = Field(default=6, ge=1, le=8)
    KNOWLEDGE_MIN_VECTOR_SIMILARITY: float = Field(default=0.35, ge=-1, le=1)
    KNOWLEDGE_MIN_KEYWORD_TERMS: int = Field(default=2, ge=1)
    # Spec 12: stricter usable-evidence gate applied after the candidate gates.
    KNOWLEDGE_EVIDENCE_MIN_SIMILARITY: float = Field(default=0.5, ge=0, le=1)
    KNOWLEDGE_EVIDENCE_MIN_KEYWORD_TERMS: int = Field(default=3, ge=1)
    KNOWLEDGE_EVIDENCE_MIN_KEYWORD_COVERAGE: float = Field(default=0.5, ge=0, le=1)
    KNOWLEDGE_DOMAIN_BOOST: float = Field(default=1.2, ge=1, le=5)
    KNOWLEDGE_CHUNK_TARGET_TOKENS: int = Field(default=200, ge=16, le=254)
    KNOWLEDGE_CHUNK_OVERLAP_TOKENS: int = Field(default=35, ge=0, le=128)
    # 254 = MiniLM limit 256 minus [CLS] and [SEP]; fastembed truncates silently above it.
    KNOWLEDGE_CHUNK_MAX_TOKENS: int = Field(default=254, ge=16, le=254)
    KNOWLEDGE_MIN_CHARS_PER_PAGE: int = Field(default=200, ge=0)
    KNOWLEDGE_EMBED_BATCH: int = Field(default=32, ge=1, le=256)
    # Comma-separated `source_id:max_pages`; empty = no limits.
    KNOWLEDGE_PAGE_LIMITS: str = ""
    KNOWLEDGE_GRAPH_MAX_DEPTH: int = Field(default=5, ge=1, le=5)

    # ------------------------------------------------------------------ #
    # Incident intelligence and priority (Spec 07). Priority is a heuristic,
    # not an official commitment. Weights must sum to 1 (±0.001) and band
    # thresholds must be strictly descending (validate_priority_settings).
    # ------------------------------------------------------------------ #
    GROQ_REASONING_MODEL: str = "openai/gpt-oss-20b"
    INTELLIGENCE_LLM_TIMEOUT_SECONDS: float = Field(default=45.0, ge=5, le=120)
    INTELLIGENCE_RETRIEVAL_LIMIT: int = Field(default=6, ge=1, le=8)
    INTELLIGENCE_GRAPH_DEPTH: int = Field(default=3, ge=1, le=5)
    INTELLIGENCE_MAX_PATHS: int = Field(default=20, ge=1, le=100)
    INTELLIGENCE_GENERATE_MAX_PER_HOUR: int = Field(default=10, ge=1)
    PRIORITY_W_SEVERITY: float = Field(default=0.25, ge=0, le=1)
    PRIORITY_W_CASCADING: float = Field(default=0.25, ge=0, le=1)
    PRIORITY_W_SAFETY: float = Field(default=0.20, ge=0, le=1)
    PRIORITY_W_POPULATION: float = Field(default=0.10, ge=0, le=1)
    PRIORITY_W_CRITICAL_INFRA: float = Field(default=0.10, ge=0, le=1)
    PRIORITY_W_RECURRENCE: float = Field(default=0.05, ge=0, le=1)
    PRIORITY_W_WAITING: float = Field(default=0.05, ge=0, le=1)
    PRIORITY_BAND_CRITICAL: float = Field(default=80.0, ge=0, le=100)
    PRIORITY_BAND_HIGH: float = Field(default=60.0, ge=0, le=100)
    PRIORITY_BAND_MODERATE: float = Field(default=35.0, ge=0, le=100)
    PRIORITY_WAITING_FULL_HOURS: float = Field(default=168.0, gt=0)

    # ------------------------------------------------------------------ #
    # Spec 08: demonstration SLA targets per priority band (not official
    # municipal commitments). Computed on read; no background scheduler.
    # ------------------------------------------------------------------ #
    SLA_RESPONSE_MINUTES_CRITICAL: int = Field(default=15, ge=1)
    SLA_RESPONSE_MINUTES_HIGH: int = Field(default=120, ge=1)
    SLA_RESPONSE_MINUTES_MODERATE: int = Field(default=1440, ge=1)
    SLA_RESPONSE_MINUTES_LOW: int = Field(default=2880, ge=1)
    SLA_RESOLUTION_HOURS_CRITICAL: int = Field(default=24, ge=1)
    SLA_RESOLUTION_HOURS_HIGH: int = Field(default=24, ge=1)
    SLA_RESOLUTION_HOURS_MODERATE: int = Field(default=72, ge=1)
    SLA_RESOLUTION_HOURS_LOW: int = Field(default=168, ge=1)

    # ------------------------------------------------------------------ #
    # Validators
    # ------------------------------------------------------------------ #

    @model_validator(mode="after")
    def validate_priority_settings(self) -> "Settings":
        # Spec 07: reject invalid priority configuration at startup.
        validate_priority_weights((
            self.PRIORITY_W_SEVERITY,
            self.PRIORITY_W_CASCADING,
            self.PRIORITY_W_SAFETY,
            self.PRIORITY_W_POPULATION,
            self.PRIORITY_W_CRITICAL_INFRA,
            self.PRIORITY_W_RECURRENCE,
            self.PRIORITY_W_WAITING,
        ))
        validate_band_thresholds(
            self.PRIORITY_BAND_CRITICAL, self.PRIORITY_BAND_HIGH, self.PRIORITY_BAND_MODERATE
        )
        return self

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

    @field_validator("ALEMBIC_DATABASE_URL")
    @classmethod
    def validate_alembic_url(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        if not raw:
            return value
        try:
            parsed = urlsplit(raw)
            if (
                parsed.scheme == "postgresql+psycopg"
                and parsed.hostname
                and (parsed.port is None or 1 <= parsed.port <= 65535)
                and not parsed.fragment
                and not any(char.isspace() for char in raw)
            ):
                return value
        except ValueError:
            pass
        raise ValueError("ALEMBIC_DATABASE_URL must be a valid postgresql+psycopg:// URL.")

    @field_validator("COOKIE_SECURE")
    @classmethod
    def validate_cookie_secure(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in ("", "true", "false"):
            raise ValueError("COOKIE_SECURE must be true, false or empty.")
        return value

    @field_validator("COOKIE_SAMESITE")
    @classmethod
    def validate_cookie_samesite(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in ("", "lax", "strict", "none"):
            raise ValueError("COOKIE_SAMESITE must be lax, strict, none or empty.")
        return value

    @model_validator(mode="after")
    def validate_cookie_policy(self) -> "Settings":
        if self.APP_ENV != "development" and not self.cookie_secure:
            raise ValueError("Refresh cookies must be Secure outside development.")
        if self.cookie_samesite == "none" and not self.cookie_secure:
            raise ValueError("SameSite=None requires Secure cookies.")
        # Production applies the stricter strength check in build_origins_list.
        if self.APP_ENV == "staging" and len(self.secret_key) < 32:
            raise ValueError("SECRET_KEY must be at least 32 characters outside development.")
        return self

    @model_validator(mode="after")
    def build_origins_list(self) -> "Settings":
        """
        Merge FRONTEND_ORIGIN and the comma-separated ALLOWED_ORIGINS string
        into a deduplicated list. In development mode, localhost origins are
        always included.
        """
        raw = self.ALLOWED_ORIGINS or ""
        parts = [o.strip() for o in raw.split(",") if o.strip()]
        parts.append(self.FRONTEND_ORIGIN.strip())

        if self.APP_ENV == "development":
            parts.extend(["http://localhost:5173", "http://localhost:3000"])

        if "*" in parts:
            raise ValueError("Wildcard CORS origins are incompatible with credentials.")

        if self.APP_ENV == "production":
            secret = self.secret_key
            folded = secret.lower()
            if (
                len(secret) < 32
                or len(set(secret)) < 12
                or secret in (secret + secret)[1:-1]  # repeated substring
                or any(char.isspace() for char in secret)
                or any(marker in folded for marker in (
                    "placeholder", "replace", "changeme", "change-me",
                    "your-secret", "secret-key", "example", "password",
                    "0123456789abcdef", "abcdefghijklmnopqrstuvwxyz",
                ))
            ):
                raise ValueError("Production SECRET_KEY must be a generated strong secret.")
            if self.DEBUG:
                raise ValueError("Production DEBUG must be disabled.")
            for origin in parts:
                if not self._is_production_origin(origin):
                    raise ValueError("Production CORS origins must be explicit HTTPS origins.")

        seen: list[str] = []
        for p in parts:
            if p not in seen:
                seen.append(p)
        self._origins_list = seen
        return self

    # ------------------------------------------------------------------ #
    # Computed properties
    # ------------------------------------------------------------------ #

    @staticmethod
    def _is_production_origin(origin: str) -> bool:
        try:
            parsed = urlsplit(origin)
            return (
                parsed.scheme == "https"
                and bool(parsed.hostname)
                and parsed.hostname != "localhost"
                and not parsed.hostname.endswith(".localhost")
                and parsed.username is None
                and (parsed.port is None or 1 <= parsed.port <= 65535)
                and origin == f"https://{parsed.netloc}"
                and not any(char.isspace() or char in "*\\%" for char in origin)
            )
        except ValueError:
            return False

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
        return self.database_url.replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)

    @property
    def supabase_service_key(self) -> str:
        """Return the raw SUPABASE_SERVICE_KEY string. Use only where required."""
        return self.SUPABASE_SERVICE_KEY.get_secret_value()

    @property
    def cookie_secure(self) -> bool:
        if self.COOKIE_SECURE:
            return self.COOKIE_SECURE == "true"
        return self.APP_ENV != "development"

    @property
    def cookie_samesite(self) -> str:
        if self.COOKIE_SAMESITE:
            return self.COOKIE_SAMESITE
        return "lax" if self.APP_ENV == "development" else "none"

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
    try:
        return Settings()
    except ValidationError as exc:
        # Pydantic's formatted messages and error dictionaries can contain input.
        fields = sorted({
            error["loc"][0]
            for error in exc.errors(include_input=False, include_context=False)
            if error["loc"] and error["loc"][0] in Settings.model_fields
        })
    except SettingsError:
        fields = []

    from app.core.exceptions import ConfigurationError

    hint = f" Check these settings: {', '.join(fields)}." if fields else ""
    raise ConfigurationError(f"Invalid application configuration.{hint}")
