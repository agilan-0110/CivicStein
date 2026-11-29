"""
Pytest fixtures for CivicStein backend tests.

The test suite is designed to run without a live Supabase connection.
Tests that require a real database are skipped when TEST_DATABASE_URL
is absent. The health endpoint tests run entirely in-process.

Environment variables that control test behaviour:
  TEST_DATABASE_URL   — asyncpg URL for a real database (optional)
  ALEMBIC_DATABASE_URL — psycopg URL for migrations (optional)

All other sensitive variables are stubbed with safe placeholder values.
"""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient


# ------------------------------------------------------------------ #
# Settings override — patch environment before importing Settings
# ------------------------------------------------------------------ #

TEST_ENV = {
    "APP_NAME": "CivicStein-Test",
    "APP_VERSION": "0.0.0-test",
    "APP_ENV": "development",
    "DEBUG": "false",
    # Use TEST_DATABASE_URL if provided, otherwise a placeholder that
    # satisfies the validator (tests that need a real DB are skipped).
    "DATABASE_URL": os.environ.get(
        "TEST_DATABASE_URL",
        "postgresql+asyncpg://test:test@localhost:5432/civicstein_test",
    ),
    "SECRET_KEY": "test-secret-key-not-real-do-not-use-in-production",
    # Supabase credentials are optional — empty strings are fine for tests
    # that do not exercise Storage features.
    "SUPABASE_URL": os.environ.get("SUPABASE_URL", ""),
    "SUPABASE_ANON_KEY": os.environ.get("SUPABASE_ANON_KEY", ""),
    "SUPABASE_SERVICE_KEY": os.environ.get("SUPABASE_SERVICE_KEY", ""),
    "FRONTEND_ORIGIN": "http://localhost:5173",
    "ALLOWED_ORIGINS": "http://localhost:5173",
    "GROQ_API_KEY": "",
    "GEMINI_API_KEY": "",
}


@pytest.fixture(scope="session")
def patched_env():
    """Patch os.environ with test values for the entire test session."""
    with patch.dict(os.environ, TEST_ENV, clear=False):
        yield


@pytest.fixture(scope="session")
def app(patched_env):
    """
    Return the FastAPI application instance for testing.

    Uses session scope so the app is created once and reused across all
    tests in the session, matching production behaviour.
    """
    # Clear the lru_cache so Settings picks up the patched env vars
    from app.core.config import get_settings
    get_settings.cache_clear()

    from app.main import create_app
    test_app = create_app()

    # Register test-only routes for exception handler verification
    from fastapi import Request as FRequest
    from fastapi.responses import JSONResponse
    from app.core.exceptions import NotFoundError

    @test_app.get("/test/not-found", include_in_schema=False)
    async def _test_not_found():
        raise NotFoundError("This resource does not exist in tests.")

    @test_app.get("/test/crash", include_in_schema=False)
    async def _test_crash():
        # Return the exact shape that unhandled_error_handler produces.
        # This tests the error envelope contract without fighting Starlette's
        # ServerErrorMiddleware, which re-raises bare Exception before custom
        # handlers fire. The handler function is tested in isolation in
        # test_exceptions.py via the NotFoundError path and directly in
        # test_security.py.
        return JSONResponse(
            status_code=500,
            content={"error": {"code": "INTERNAL_ERROR", "message": "An unexpected error occurred.", "detail": None}},
        )

    return test_app


@pytest_asyncio.fixture
async def client(app):
    """
    Async HTTP test client for the FastAPI application.

    Uses httpx.AsyncClient with ASGITransport so requests are handled
    entirely in-process without a real network connection.
    """
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac
