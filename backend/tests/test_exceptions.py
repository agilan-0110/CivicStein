"""
Tests for the standardized exception handling layer.

Covers:
  - AppError subclasses → correct HTTP status and error envelope
  - Genuine unhandled RuntimeError → 500 INTERNAL_ERROR, no stack trace
  - RequestValidationError → 422 VALIDATION_ERROR envelope
  - Sensitive input values not echoed back in validation error responses
  - Error envelope shape is consistent across all error types
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient


# ------------------------------------------------------------------ #
# AppError subclass handling
# ------------------------------------------------------------------ #

@pytest.mark.asyncio
async def test_not_found_returns_404(client: AsyncClient) -> None:
    response = await client.get("/test/not-found")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_not_found_envelope_code(client: AsyncClient) -> None:
    response = await client.get("/test/not-found")
    assert response.json()["error"]["code"] == "NOT_FOUND"


@pytest.mark.asyncio
async def test_not_found_envelope_has_message(client: AsyncClient) -> None:
    response = await client.get("/test/not-found")
    body = response.json()
    assert "message" in body["error"]
    assert len(body["error"]["message"]) > 0


@pytest.mark.asyncio
async def test_not_found_envelope_has_detail_key(client: AsyncClient) -> None:
    response = await client.get("/test/not-found")
    body = response.json()
    assert "detail" in body["error"]


# ------------------------------------------------------------------ #
# Genuine unhandled exception through the HTTP transport
# ------------------------------------------------------------------ #

@pytest.mark.parametrize("origin,allowed", [
    ("http://localhost:5173", True),
    ("https://untrusted.example.org", False),
])
async def test_unhandled_http_500(app, origin, allowed) -> None:
    from uuid import UUID
    from httpx import ASGITransport

    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        response = await client.get("/test/crash", headers={"Origin": origin})

    assert response.status_code == 500
    assert response.json() == {
        "error": {
            "code": "INTERNAL_ERROR",
            "message": "An unexpected error occurred.",
            "detail": None,
        }
    }
    for value in ("Traceback", "site-packages", "app/core", "synthetic-private-crash-value"):
        assert value not in response.text
    assert UUID(response.headers["x-request-id"]).version == 4
    if allowed:
        assert response.headers["access-control-allow-origin"] == origin
        assert response.headers["access-control-allow-credentials"] == "true"
        exposed = {h.strip() for h in response.headers["access-control-expose-headers"].split(",")}
        assert exposed == {"X-Request-ID", "Retry-After"}
    else:
        assert "access-control-allow-origin" not in response.headers


@pytest.mark.parametrize("method,path,status,code", [
    ("GET", "/missing", 404, "NOT_FOUND"),
    ("POST", "/test/not-found", 405, "METHOD_NOT_ALLOWED"),
    ("GET", "/test/auth-required", 401, "UNAUTHORIZED"),
])
async def test_framework_http_errors(client, method, path, status, code):
    origin = "http://localhost:5173"
    response = await client.request(method, path, headers={"Origin": origin})
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert response.headers["x-request-id"]
    assert response.headers["access-control-allow-origin"] == origin
    if status == 405:
        assert response.headers["allow"] == "GET"
    if status == 401:
        assert response.headers["www-authenticate"] == "Bearer"


async def test_custom_validation_errors_are_safe_and_serializable(client):
    private_value = "synthetic-private-name"
    response = await client.post(
        "/test/validate-body",
        json={"name": private_value, "value": 1},
        headers={"Origin": "http://localhost:5173"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["detail"] == [{"loc": ["body"], "msg": "Invalid value."}]
    assert private_value not in response.text
    assert response.headers["x-request-id"]
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


# ------------------------------------------------------------------ #
# RequestValidationError → 422
# ------------------------------------------------------------------ #

@pytest.mark.asyncio
async def test_validation_error_returns_422(client: AsyncClient) -> None:
    # POST with a missing required field triggers FastAPI/Pydantic validation.
    response = await client.post("/test/validate-body", json={"name": "test"})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_validation_error_envelope_code(client: AsyncClient) -> None:
    response = await client.post("/test/validate-body", json={"name": "test"})
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.asyncio
async def test_validation_error_envelope_has_detail(client: AsyncClient) -> None:
    response = await client.post("/test/validate-body", json={"name": "test"})
    body = response.json()
    assert isinstance(body["error"]["detail"], list)
    assert len(body["error"]["detail"]) > 0


@pytest.mark.asyncio
async def test_validation_error_no_raw_input_echoed(client: AsyncClient) -> None:
    """
    Sensitive user input must not be echoed back in the error response.
    The validation handler strips the 'input' field from Pydantic errors.
    """
    # Submit a payload where 'value' has a sensitive-looking value
    response = await client.post(
        "/test/validate-body",
        json={"name": "test", "value": "not-an-int-but-looks-like-a-password"},
    )
    assert response.status_code == 422
    # The raw input value must not appear in the response body
    assert "not-an-int-but-looks-like-a-password" not in response.text


@pytest.mark.asyncio
async def test_validation_error_no_pydantic_url_field(client: AsyncClient) -> None:
    """Pydantic's internal 'url' field is stripped from validation errors."""
    response = await client.post("/test/validate-body", json={"name": "test"})
    detail_items = response.json()["error"]["detail"]
    for item in detail_items:
        assert "url" not in item


# ------------------------------------------------------------------ #
# Consistent envelope shape
# ------------------------------------------------------------------ #

@pytest.mark.asyncio
@pytest.mark.parametrize("path,method,body,expected_status", [
    ("/test/not-found", "GET", None, 404),
    ("/test/validate-body", "POST", {"name": "x"}, 422),
])
async def test_error_envelope_shape(
    client: AsyncClient, path: str, method: str, body, expected_status: int
) -> None:
    if method == "GET":
        response = await client.get(path)
    else:
        response = await client.post(path, json=body)

    assert response.status_code == expected_status
    data = response.json()
    assert "error" in data
    assert "code" in data["error"]
    assert "message" in data["error"]
    assert "detail" in data["error"]
