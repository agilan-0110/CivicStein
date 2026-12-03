"""
Tests for the health (liveness) and readiness endpoints.

Liveness (/api/v1/health):
  - Returns 200 without touching the database
  - Includes status, version, env fields
  - Every response includes X-Request-ID

Readiness (/api/v1/ready):
  - Returns 200 {"status":"ready"} when database is reachable
  - Returns 503 when database is unreachable
  - Uses the standard error envelope on 503

Root (/):
  - Returns 200
  - Does not advertise /docs in production mode
"""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient


# ------------------------------------------------------------------ #
# Liveness endpoint
# ------------------------------------------------------------------ #

@pytest.mark.asyncio
async def test_health_returns_200(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_health_body_status_ok(client: AsyncClient) -> None:
    data = (await client.get("/api/v1/health")).json()
    assert data["status"] == "ok"


@pytest.mark.asyncio
async def test_health_body_has_version(client: AsyncClient) -> None:
    data = (await client.get("/api/v1/health")).json()
    assert isinstance(data["version"], str)
    assert len(data["version"]) > 0


@pytest.mark.asyncio
async def test_health_body_has_env(client: AsyncClient) -> None:
    data = (await client.get("/api/v1/health")).json()
    assert "env" in data


@pytest.mark.asyncio
async def test_health_x_request_id_present(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")
    assert "x-request-id" in response.headers


@pytest.mark.asyncio
async def test_health_x_request_id_unique(client: AsyncClient) -> None:
    r1 = await client.get("/api/v1/health")
    r2 = await client.get("/api/v1/health")
    assert r1.headers["x-request-id"] != r2.headers["x-request-id"]


# ------------------------------------------------------------------ #
# Readiness endpoint (mocked database)
# ------------------------------------------------------------------ #

@pytest.mark.asyncio
async def test_ready_returns_200_when_db_connected(
    client: AsyncClient, mock_get_db, mock_db_connected
) -> None:
    response = await client.get("/api/v1/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "ready"
    assert response.json()["database"] == "connected"


@pytest.mark.asyncio
async def test_ready_returns_503_when_db_unreachable(
    client: AsyncClient, mock_get_db, mock_db_disconnected
) -> None:
    response = await client.get("/api/v1/ready")
    assert response.status_code == 503


@pytest.mark.asyncio
async def test_ready_503_uses_error_envelope(
    client: AsyncClient, mock_get_db, mock_db_disconnected
) -> None:
    response = await client.get("/api/v1/ready")
    body = response.json()
    assert "error" in body
    assert body["error"]["code"] == "SERVICE_UNAVAILABLE"


@pytest.mark.asyncio
async def test_ready_has_x_request_id(
    client: AsyncClient, mock_get_db, mock_db_connected
) -> None:
    response = await client.get("/api/v1/ready")
    assert "x-request-id" in response.headers


# ------------------------------------------------------------------ #
# Root endpoint
# ------------------------------------------------------------------ #

@pytest.mark.asyncio
async def test_root_returns_200(client: AsyncClient) -> None:
    response = await client.get("/")
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_root_body_has_message(client: AsyncClient) -> None:
    data = (await client.get("/")).json()
    assert "message" in data


@pytest.mark.asyncio
async def test_root_x_request_id_present(client: AsyncClient) -> None:
    response = await client.get("/")
    assert "x-request-id" in response.headers


@pytest.mark.asyncio
async def test_root_no_docs_in_production() -> None:
    """In production mode, the root endpoint must not advertise /docs."""
    prod_env = {
        "APP_ENV": "production",
        "DATABASE_URL": "postgresql+asyncpg://test:test@localhost:5432/civicstein_test",
        "SECRET_KEY": "f4b9d3c6e8a2057b0d49f8c3a7b156e2",
        "FRONTEND_ORIGIN": "https://app.example.org",
        "ALLOWED_ORIGINS": "",
        "SUPABASE_URL": "",
        "SUPABASE_ANON_KEY": "",
        "SUPABASE_SERVICE_KEY": "",
        "GROQ_API_KEY": "",
        "GEMINI_API_KEY": "",
        # Production must use the secure cookie defaults.
        "COOKIE_SECURE": "",
        "COOKIE_SAMESITE": "",
    }
    with patch.dict(os.environ, prod_env):
        from app.core.config import get_settings
        get_settings.cache_clear()
        from app.main import create_app
        prod_app = create_app()
        get_settings.cache_clear()

    async with AsyncClient(
        transport=ASGITransport(app=prod_app), base_url="http://test"
    ) as c:
        response = await c.get("/")
        body = response.json()
        assert "docs" not in body

        for path in ("/docs", "/redoc", "/openapi.json"):
            assert (await c.get(path)).status_code == 404


async def test_lifespan_and_liveness_without_database(app):
    with patch("app.core.database.get_engine", side_effect=AssertionError("Unexpected DB access")):
        async with app.router.lifespan_context(app):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                response = await client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
