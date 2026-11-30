"""
Pytest fixtures for CivicStein backend tests.

ISOLATION STRATEGY
==================
Tests run against a fully in-process FastAPI application with a patched
environment. No .env file is read; all variables are set explicitly in
TEST_ENV below so that system-level environment variables cannot bleed in.

A real database is NEVER used for unit/integration tests in this suite.
Database connectivity is tested via mocks. If a live isolated database is
configured via TEST_DATABASE_URL, those tests are gated behind a skip
condition and must be run explicitly.

ENVIRONMENT VARIABLE PRECEDENCE
================================
On Windows, OS-level environment variables take precedence over .env file
values. The conftest uses patch.dict(os.environ, TEST_ENV, clear=False) to
override specific variables. If a system variable like GROQ_API_KEY is set
at the OS level and not listed in TEST_ENV, it will reach the Settings model.
All credentials that could affect test isolation are listed in TEST_ENV.
"""

from __future__ import annotations

import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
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
    "FRONTEND_ORIGIN": "http://localhost:5173",
    "ALLOWED_ORIGINS": "http://localhost:5173",
    "GROQ_API_KEY": "",
    "GEMINI_API_KEY": "",
    "LOG_LEVEL": "",
}


@pytest.fixture(scope="session")
def patched_env():
    """
    Patch os.environ with isolated test values for the entire test session.
    This overrides any system-level or .env file values for the listed keys.
    """
    with patch.dict(os.environ, TEST_ENV, clear=False):
        yield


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
    from fastapi.responses import JSONResponse

    @test_app.get("/test/not-found", include_in_schema=False)
    async def _test_not_found():
        raise NotFoundError("This resource does not exist in tests.")

    @test_app.post("/test/validate-body", include_in_schema=False)
    async def _test_validate_body(payload: _RequiredBody):
        return {"received": True}

    # Genuine unhandled exception — the route raises without catching.
    # With exception_handlers registered in the FastAPI constructor,
    # Starlette's ServerErrorMiddleware calls our handler before re-raising.
    @test_app.get("/test/crash", include_in_schema=False)
    async def _test_crash():
        raise RuntimeError("Deliberate unhandled crash for test coverage.")

    return test_app


# ------------------------------------------------------------------ #
# Pydantic model used by the validation test route
# ------------------------------------------------------------------ #

from pydantic import BaseModel  # noqa: E402  (after fixtures for readability)


class _RequiredBody(BaseModel):
    name: str
    value: int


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


@pytest.fixture
def mock_get_db():
    """
    Patch get_db so the readiness endpoint receives a mock session
    without attempting a real database connection.
    Patches the reference as imported in app.main.
    """
    mock_session = MagicMock()

    async def _fake_get_db():
        yield mock_session

    with patch("app.main.get_db", _fake_get_db):
        yield mock_session
