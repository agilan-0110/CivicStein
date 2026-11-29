"""
Tests for the health (liveness) and root endpoints.

The liveness endpoint must:
  - Return 200 without querying the database
  - Include status, version and env fields
  - Include an X-Request-ID header on every response

These tests run entirely in-process and require no live database.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_health_returns_200(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_health_response_body(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")
    data = response.json()
    assert data["status"] == "ok"
    assert "version" in data
    assert "env" in data


@pytest.mark.asyncio
async def test_health_version_is_string(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")
    data = response.json()
    assert isinstance(data["version"], str)
    assert len(data["version"]) > 0


@pytest.mark.asyncio
async def test_root_returns_200(client: AsyncClient) -> None:
    response = await client.get("/")
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_root_response_body(client: AsyncClient) -> None:
    response = await client.get("/")
    data = response.json()
    assert "message" in data
    assert "version" in data


@pytest.mark.asyncio
async def test_request_id_header_present_on_health(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")
    assert "x-request-id" in response.headers


@pytest.mark.asyncio
async def test_request_id_header_present_on_root(client: AsyncClient) -> None:
    response = await client.get("/")
    assert "x-request-id" in response.headers


@pytest.mark.asyncio
async def test_request_id_is_unique_per_request(client: AsyncClient) -> None:
    r1 = await client.get("/api/v1/health")
    r2 = await client.get("/api/v1/health")
    assert r1.headers["x-request-id"] != r2.headers["x-request-id"]
