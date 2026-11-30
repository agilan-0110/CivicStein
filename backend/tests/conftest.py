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
    "FRONTEND_ORIGIN": "http://localhost:5173",
    "ALLOWED_ORIGINS": "http://localhost:5173",
    "GROQ_API_KEY": "",
    "GEMINI_API_KEY": "",
    "LOG_LEVEL": "",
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


@pytest.fixture
def mock_get_db(app):
    """Supply a mock session through FastAPI's dependency override API."""
    from app.core.database import get_db

    mock_session = MagicMock()

    async def fake_get_db():
        yield mock_session

    with patch.dict(app.dependency_overrides, {get_db: fake_get_db}):
        yield mock_session
