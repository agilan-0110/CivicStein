"""
Pytest fixtures for CivicStein backend tests.

ISOLATION STRATEGY
==================
Tests run against a fully in-process FastAPI application with a patched
environment. No .env file is read; all variables are set explicitly in
TEST_ENV below so that system-level environment variables cannot bleed in.

Database calls are mocked. The suite ignores inherited application settings
and disables dotenv loading.
"""

from __future__ import annotations

import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from pydantic import BaseModel, field_validator
from httpx import ASGITransport, AsyncClient

# ------------------------------------------------------------------ #
# Isolated test environment — all sensitive values are placeholders.
# Never fall back to real credentials here.
# ------------------------------------------------------------------ #

TEST_ENV = {
    "APP_NAME": "CivicStein-Test",
    "APP_VERSION": "0.0.0-test",
    "APP_ENV": "development",
    "DEBUG": "false",
    # DATABASE_URL satisfies the postgresql+asyncpg:// validator.
    # The engine is never actually connected in unit tests.
    "DATABASE_URL": "postgresql+asyncpg://test:test@localhost:5432/civicstein_test",
    "ALEMBIC_DATABASE_URL": "",
    "TEST_DATABASE_URL": "",
    "DB_POOL_SIZE": "2",
    "DB_MAX_OVERFLOW": "3",
    "DB_POOL_TIMEOUT": "30",
    "DB_POOL_RECYCLE": "1800",
    # Supabase credentials are empty — Storage tests mock the client.
    "SUPABASE_URL": "",
    "SUPABASE_ANON_KEY": "",
    "SUPABASE_SERVICE_KEY": "",
    "SECRET_KEY": "test-secret-key-not-real-32-chars-exactly!!",
    "PUBLIC_SANDBOX_ENABLED": "false",
    "FRONTEND_ORIGIN": "http://localhost:5173",
    "ALLOWED_ORIGINS": "http://localhost:5173",
    "GROQ_API_KEY": "",
    "GEMINI_API_KEY": "",
    "LOG_LEVEL": "",
    "ACCESS_TOKEN_TTL_SECONDS": "900",
    "REFRESH_TOKEN_TTL_SECONDS": "604800",
    "SESSION_ABSOLUTE_TTL_SECONDS": "2592000",
    "ACTIVATION_TOKEN_TTL_SECONDS": "172800",
    "COOKIE_SECURE": "false",
    "COOKIE_SAMESITE": "lax",
    "LOGIN_MAX_ATTEMPTS_PER_EMAIL_IP": "5",
    "LOGIN_MAX_ATTEMPTS_PER_IP": "20",
    "LOGIN_WINDOW_SECONDS": "900",
    "REGISTRATION_MAX_PER_IP": "10",
    "REGISTRATION_WINDOW_SECONDS": "3600",
    "EVIDENCE_BUCKET": "test-evidence",
    "SIGNED_URL_TTL_SECONDS": "300",
    "GUEST_REPORTS_MAX_PER_IP": "10",
    "GUEST_REPORTS_WINDOW_SECONDS": "3600",
    "WORKER_ENABLED": "false",
    "WORKER_POLL_SECONDS": "3",
    "JOB_LEASE_SECONDS": "300",
    "JOB_MAX_ATTEMPTS": "3",
    "AI_PROVIDER_TIMEOUT_SECONDS": "30",
    "GROQ_TRANSCRIPTION_MODEL": "whisper-large-v3",
    "GROQ_TEXT_MODEL": "openai/gpt-oss-20b",
    "GEMINI_VISION_MODEL": "gemini-3.5-flash-lite",
    # Deterministic hash embedder: the suite never downloads or loads a model.
    "EMBEDDING_BACKEND": "fake",
    "EMBEDDING_MODEL": "sentence-transformers/all-MiniLM-L6-v2",
    "EMBEDDING_CACHE_DIR": ".cache/fastembed",
    "CORRELATION_RADIUS_M": "100",
    "CORRELATION_WINDOW_HOURS": "336",
    "CORRELATION_W_SPATIAL": "0.30",
    "CORRELATION_W_DEPENDENCY": "0.30",
    "CORRELATION_W_SEMANTIC": "0.25",
    "CORRELATION_W_TEMPORAL": "0.10",
    "CORRELATION_W_HISTORY": "0.05",
    "CORRELATION_RECORD_THRESHOLD": "0.30",
    "CORRELATION_PROPOSAL_THRESHOLD": "0.55",
    "CORRELATION_MIN_DEPENDENCY": "0.40",
    "CORRELATION_AUTO_THRESHOLD": "0.80",
    "CORRELATION_AUTO_MIN_CATEGORY_CONFIDENCE": "0.70",
    "CORRELATION_AUTO_MIN_CATEGORY_MARGIN": "0.20",
    "REPROCESS_MAX_PER_HOUR": "20",
    # Knowledge base, retrieval and graph (Spec 06)
    "KNOWLEDGE_DIR": "",
    "KNOWLEDGE_VECTOR_K": "12",
    "KNOWLEDGE_KEYWORD_K": "12",
    "KNOWLEDGE_RRF_K": "60",
    "KNOWLEDGE_RESULT_LIMIT": "6",
    "KNOWLEDGE_MIN_VECTOR_SIMILARITY": "0.35",
    "KNOWLEDGE_MIN_KEYWORD_TERMS": "2",
    "KNOWLEDGE_EVIDENCE_MIN_SIMILARITY": "0.5",
    "KNOWLEDGE_EVIDENCE_MIN_KEYWORD_TERMS": "3",
    "KNOWLEDGE_EVIDENCE_MIN_KEYWORD_COVERAGE": "0.5",
    "KNOWLEDGE_DOMAIN_BOOST": "1.2",
    "KNOWLEDGE_CHUNK_TARGET_TOKENS": "200",
    "KNOWLEDGE_CHUNK_OVERLAP_TOKENS": "35",
    "KNOWLEDGE_CHUNK_MAX_TOKENS": "254",
    "KNOWLEDGE_MIN_CHARS_PER_PAGE": "200",
    "KNOWLEDGE_EMBED_BATCH": "32",
    "KNOWLEDGE_PAGE_LIMITS": "",
    "KNOWLEDGE_GRAPH_MAX_DEPTH": "5",
    # Incident intelligence and priority (Spec 07)
    "GROQ_REASONING_MODEL": "openai/gpt-oss-20b",
    "INTELLIGENCE_LLM_TIMEOUT_SECONDS": "45",
    "INTELLIGENCE_RETRIEVAL_LIMIT": "6",
    "INTELLIGENCE_GRAPH_DEPTH": "3",
    "INTELLIGENCE_MAX_PATHS": "20",
    "INTELLIGENCE_GENERATE_MAX_PER_HOUR": "10",
    "PRIORITY_W_SEVERITY": "0.25",
    "PRIORITY_W_CASCADING": "0.25",
    "PRIORITY_W_SAFETY": "0.20",
    "PRIORITY_W_POPULATION": "0.10",
    "PRIORITY_W_CRITICAL_INFRA": "0.10",
    "PRIORITY_W_RECURRENCE": "0.05",
    "PRIORITY_W_WAITING": "0.05",
    "PRIORITY_BAND_CRITICAL": "80",
    "PRIORITY_BAND_HIGH": "60",
    "PRIORITY_BAND_MODERATE": "35",
    "PRIORITY_WAITING_FULL_HOURS": "168",
    # Spec 08: demonstration SLA targets.
    "SLA_RESPONSE_MINUTES_CRITICAL": "15",
    "SLA_RESPONSE_MINUTES_HIGH": "120",
    "SLA_RESPONSE_MINUTES_MODERATE": "1440",
    "SLA_RESPONSE_MINUTES_LOW": "2880",
    "SLA_RESOLUTION_HOURS_CRITICAL": "24",
    "SLA_RESOLUTION_HOURS_HIGH": "24",
    "SLA_RESOLUTION_HOURS_MODERATE": "72",
    "SLA_RESOLUTION_HOURS_LOW": "168",
}


@pytest.fixture(scope="session", autouse=True)
def patched_env():
    from app.core.config import Settings, get_settings

    # Preserve OS variables needed by the Windows asyncio socket runtime.
    assert TEST_ENV.keys() == Settings.model_fields.keys()
    with patch.dict(os.environ, TEST_ENV), patch.dict(
        Settings.model_config, {"env_file": None}
    ):
        get_settings.cache_clear()
        yield
        get_settings.cache_clear()


@pytest.fixture(scope="session")
def app(patched_env):
    """
    Return the FastAPI application instance for testing.

    Session-scoped so create_app() runs once. Test-only routes are
    registered here and are not visible in production (include_in_schema=False).
    """
    from app.core.config import get_settings
    get_settings.cache_clear()

    from app.main import create_app
    test_app = create_app()

    # --- Test-only routes ---

    from app.core.exceptions import NotFoundError

    @test_app.get("/test/not-found", include_in_schema=False)
    async def _test_not_found():
        raise NotFoundError("This resource does not exist in tests.")

    @test_app.post("/test/validate-body", include_in_schema=False)
    async def _test_validate_body(payload: _RequiredBody):
        return {"received": True}

    # Genuine unhandled exception — the route raises without catching.
    # With exception_handlers registered in the FastAPI constructor,
    # Starlette's ServerErrorMiddleware calls our handler before re-raising.
    @test_app.get("/test/auth-required", include_in_schema=False)
    async def _test_auth_required():
        from fastapi import HTTPException

        raise HTTPException(status_code=401, headers={"WWW-Authenticate": "Bearer"})

    @test_app.get("/test/crash", include_in_schema=False)
    async def _test_crash():
        raise RuntimeError("synthetic-private-crash-value")

    return test_app


# ------------------------------------------------------------------ #
# Pydantic model used by the validation test route
# ------------------------------------------------------------------ #

class _RequiredBody(BaseModel):
    name: str
    value: int

    @field_validator("name")
    @classmethod
    def validate_name(cls, value):
        if value.startswith("synthetic-private-"):
            raise ValueError(f"Name rejected: {value}")
        return value


@pytest_asyncio.fixture
async def client(app):
    """
    Async HTTP test client for the FastAPI application.
    All requests are handled in-process via ASGITransport.
    """
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac


# ------------------------------------------------------------------ #
# Database mock fixture — prevents any real connection attempt
# ------------------------------------------------------------------ #

@pytest.fixture
def mock_db_connected():
    """
    Patch check_database_connection to return True (connected).
    Patches the reference as imported in app.main.
    """
    with patch(
        "app.main.check_database_connection",
        new_callable=AsyncMock,
        return_value=True,
    ) as mock:
        yield mock


@pytest.fixture
def mock_db_disconnected():
    """
    Patch check_database_connection to return False (unreachable).
    Patches the reference as imported in app.main.
    """
    with patch(
        "app.main.check_database_connection",
        new_callable=AsyncMock,
        return_value=False,
    ) as mock:
        yield mock


@pytest_asyncio.fixture
async def auth_db(app):
    """Isolated in-memory SQLite database for auth tests.

    Never connects to DATABASE_URL or any live database. Seeds the five
    fixed departments exactly as migration 0002 does.
    """
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import StaticPool

    from app.modules import registry  # noqa: F401  (registers every model)
    from app.core.database import Base, get_db
    from app.modules.departments.models import DEPARTMENT_SEED, Department

    engine = create_async_engine(
        "sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        session.add_all(Department(id=i, code=c, name=n) for i, c, n in DEPARTMENT_SEED)
        await session.commit()

    async def override_get_db():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield factory
    finally:
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()


@pytest.fixture
def mock_get_db(app):
    """Supply a mock session through FastAPI's dependency override API."""
    from app.core.database import get_db

    mock_session = MagicMock()

    async def fake_get_db():
        yield mock_session

    with patch.dict(app.dependency_overrides, {get_db: fake_get_db}):
        yield mock_session
