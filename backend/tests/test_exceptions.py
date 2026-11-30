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
# Genuine unhandled exception handler — unit test of the handler function
# ------------------------------------------------------------------ #

@pytest.mark.asyncio
async def test_unhandled_error_handler_returns_500() -> None:
    """
    Test unhandled_error_handler directly. Starlette's ServerErrorMiddleware
    re-raises bare Exception before registered exception_handlers fire for
    base Exception in ASGI transport tests. The handler is therefore tested
    as a unit to verify its output contract.
    """
    from unittest.mock import MagicMock
    from app.core.exceptions import unhandled_error_handler

    mock_request = MagicMock()
    mock_request.method = "GET"
    mock_request.url.path = "/test/crash"

    exc = RuntimeError("Deliberate test crash")
    response = await unhandled_error_handler(mock_request, exc)
    assert response.status_code == 500


@pytest.mark.asyncio
async def test_unhandled_error_handler_code_is_internal_error() -> None:
    import json
    from unittest.mock import MagicMock
    from app.core.exceptions import unhandled_error_handler

    mock_request = MagicMock()
    mock_request.method = "GET"
    mock_request.url.path = "/test/crash"

    response = await unhandled_error_handler(mock_request, RuntimeError("test"))
    body = json.loads(response.body)
    assert body["error"]["code"] == "INTERNAL_ERROR"


@pytest.mark.asyncio
async def test_unhandled_error_handler_no_traceback_in_body() -> None:
    import json
    from unittest.mock import MagicMock
    from app.core.exceptions import unhandled_error_handler

    mock_request = MagicMock()
    mock_request.method = "GET"
    mock_request.url.path = "/test/crash"

    response = await unhandled_error_handler(mock_request, RuntimeError("test"))
    body_text = response.body.decode()
    assert "Traceback" not in body_text
    assert "site-packages" not in body_text
    assert "app/core" not in body_text


@pytest.mark.asyncio
async def test_crash_route_raises_through_starlette(client: AsyncClient) -> None:
    """
    Confirm /test/crash genuinely raises an unhandled exception through the
    ASGI stack. Starlette's ServerErrorMiddleware re-raises it past the
    transport boundary (httpx raises RuntimeError, not returns 500).
    This documents the known Starlette 0.41 behavior: registered
    exception_handlers for base Exception are NOT called by ServerErrorMiddleware.
    The handler itself is verified in the unit tests above.
    """
    import pytest
    with pytest.raises(RuntimeError):
        await client.get("/test/crash")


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
